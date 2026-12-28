"""Collection and validation of the receiver's command event stream."""

import base64
import codecs
import time
from typing import Dict, List, Optional

import httpx

from ....exceptions import HyperbrowserError
from ....models.sandbox import SandboxProcessOutputEvent, SandboxProcessResult

DEFAULT_MAX_PROCESS_OUTPUT_BYTES = 64 * 1024 * 1024

# How long to keep trying to resume a broken output stream. A sandbox that moves
# to another machine can be away for a few minutes.
STREAM_RESUME_WINDOW_SECONDS = 300.0
STREAM_RESUME_FIRST_DELAY_SECONDS = 0.25
STREAM_RESUME_MAX_DELAY_SECONDS = 5.0
# A quiet command's stream carries only pings, every 15 seconds. Once a stream
# has worked for this long, a later break counts as a new one.
STREAM_HEALTHY_SECONDS = 10.0
_RESUMABLE_STATUS_CODES = {429, 502, 503, 504}


class StreamEnded(Exception):
    """The stream ended cleanly, but without the command's completion event."""


def _is_resumable(error: BaseException) -> bool:
    if isinstance(error, HyperbrowserError):
        if error.status_code:
            return error.status_code in _RESUMABLE_STATUS_CODES
        return isinstance(error.original_error, httpx.TransportError)
    return isinstance(error, (StreamEnded, httpx.TransportError))


class StreamResume:
    """Decides whether and when to reopen a command's output stream.

    Reopening only reads: it never starts the command again.
    """

    def __init__(self) -> None:
        self._broken_since: Optional[float] = None
        self._attempts = 0
        self._opened: Optional[float] = None

    def progress(self) -> None:
        self._broken_since = None
        self._attempts = 0

    def received(self) -> None:
        """The stream delivered something, if only its headers or a ping."""
        now = time.monotonic()
        if self._opened is None:
            self._opened = now
        elif now - self._opened >= STREAM_HEALTHY_SECONDS:
            self.progress()

    def delay(self, error: BaseException) -> Optional[float]:
        """Seconds to wait before the next attempt, or None to give up."""
        self._opened = None
        if not _is_resumable(error):
            return None
        now = time.monotonic()
        if self._broken_since is None:
            self._broken_since = now
        if now - self._broken_since >= STREAM_RESUME_WINDOW_SECONDS:
            return None
        delay = STREAM_RESUME_FIRST_DELAY_SECONDS * 2 ** min(self._attempts, 10)
        self._attempts += 1
        return min(delay, STREAM_RESUME_MAX_DELAY_SECONDS)


class ProcessOutput:
    def __init__(self, process_id: str, max_bytes: int):
        self.process_id = process_id
        self.max_bytes = max_bytes
        self.size = 0
        self.seq = 0
        self.resumed = False
        self._last_failure: Optional[HyperbrowserError] = None
        self.events: List[SandboxProcessOutputEvent] = []
        self.result: Optional[SandboxProcessResult] = None
        self.error: Optional[BaseException] = None
        self._chunks: Dict[str, List[str]] = {"stdout": [], "stderr": []}
        self._decoders = {
            stream: codecs.getincrementaldecoder("utf-8")(errors="replace")
            for stream in ("stdout", "stderr", "system")
        }

    def failure(
        self,
        message: str,
        code: str = "incomplete_output",
        details: Optional[Dict[str, int]] = None,
        cause: Optional[BaseException] = None,
    ) -> HyperbrowserError:
        self._last_failure = HyperbrowserError(
            message,
            code=code,
            service="runtime",
            details={
                "process_id": self.process_id,
                "last_seq": self.seq,
                **(details or {}),
            },
            cause=cause,
        )
        return self._last_failure

    def resume_request(self) -> Dict[str, object]:
        """Arguments for reading the output that has not arrived yet."""
        self.resumed = True
        return {
            "path": f"/sandbox/processes/{self.process_id}/stream",
            "params": {"from_seq": self.seq + 1, "encoding": "base64"},
        }

    def stream_failure(self, error: BaseException) -> BaseException:
        """The error to report once the stream cannot be resumed."""
        if error is self._last_failure:
            return error  # The output itself is wrong, not the stream.
        reason = str(error) or type(error).__name__
        if getattr(error, "code", None) == "replay_window_expired":
            reason = "the sandbox no longer has the missing output"
        return self.failure(
            f"Command output stream was interrupted: {reason}", cause=error
        )

    def consume(self, event) -> None:
        kind, data = event["event"], event["data"]
        if kind == "output":
            if data["seq"] != self.seq + 1:
                raise self.failure("Command output contains a sequence gap")
            stream = data["stream"]
            if stream not in self._decoders:
                raise self.failure("Unknown command output stream")
            if (
                self.resumed
                and data.get("encoding") != "base64"
                and "\ufffd" in (data["data"][:1], data["data"][-1:])
            ):
                # Older sandboxes replay each chunk as text, which loses a
                # character that was split between two chunks.
                raise self.failure("Command output could not be resumed exactly")
            raw = (
                base64.b64decode(data["data"], validate=True)
                if data.get("encoding") == "base64"
                else data["data"].encode("utf-8")
            )
            self.size += len(raw)
            if self.size > self.max_bytes:
                raise self.failure(
                    f"Command output exceeds max_output_bytes ({self.size} bytes received, limit {self.max_bytes}); increase the collection limit or disconnect a detached process",
                    "output_limit_exceeded",
                    {"max_output_bytes": self.max_bytes, "received_bytes": self.size},
                )
            self.seq = data["seq"]
            text = self._decoders[stream].decode(raw)
            self._chunks["stdout" if stream == "stdout" else "stderr"].append(text)
            self.events.append(
                SandboxProcessOutputEvent(
                    type=stream,
                    seq=self.seq,
                    data=text,
                    timestamp=data["timestamp"],
                )
            )
        elif kind == "done":
            if data.get("last_seq") != self.seq or data.get("output_truncated", False):
                raise self.failure("Receiver reported incomplete command output")
            for stream, decoder in self._decoders.items():
                self._chunks["stdout" if stream == "stdout" else "stderr"].append(
                    decoder.decode(b"", final=True)
                )
            result = dict(data)
            result["stdout"] = "".join(self._chunks["stdout"])
            result["stderr"] = "".join(self._chunks["stderr"])
            self.result = SandboxProcessResult(**result)
        elif kind == "error":
            raise self.failure(
                str(data.get("error", "Command stream failed")),
                data.get("code", "incomplete_output"),
            )


def missing_start_event(cause: Optional[Exception] = None) -> HyperbrowserError:
    return HyperbrowserError(
        "The command stream ended before its start event. The command may have "
        "started; do not retry it automatically.",
        code="incomplete_output",
        service="runtime",
        cause=cause,
    )


def client_closed() -> HyperbrowserError:
    return HyperbrowserError("the client was closed", service="runtime")


def validate_output_limit(value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("max_output_bytes must be a positive integer")
