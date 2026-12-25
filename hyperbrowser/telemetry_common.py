"""What the sync and async telemetry streams share: parsing and reconnecting."""

import json
from typing import Any, Dict, Iterator, Optional, Tuple

import httpx

from .client._request import dump_request
from .exceptions import HyperbrowserError
from .models.telemetry import SessionTelemetryEnvelope, SessionTelemetryStreamParams

RETRY_MIN_SECONDS = 1.0
RETRY_MAX_SECONDS = 30.0
# The API writes at least every 15 seconds.
IDLE_TIMEOUT_SECONDS = 45.0
MAX_FAILURES_IN_A_ROW = 10
DESTINATION_TEST_TIMEOUT_SECONDS = 45


class TelemetryFrameParser:
    """Parses the stream's frames from raw bytes.

    Lines are split here because httpx also splits on characters such as
    U+2028, which JSON strings may contain. Only complete frames are returned:
    one that was cut off must not move the point the stream resumes from.
    """

    def __init__(self) -> None:
        self._buffer = b""
        self._id: Optional[bytes] = None
        self._data: Optional[bytes] = None

    def feed(
        self, chunk: bytes
    ) -> Iterator[Tuple[int, Optional[SessionTelemetryEnvelope]]]:
        lines = (self._buffer + chunk).split(b"\n")
        self._buffer = lines.pop()
        for line in lines:
            line = line.rstrip(b"\r")
            if not line:
                seq, data, self._id, self._data = self._id, self._data, None, None
                if seq is not None and seq.isdigit():
                    envelope = None
                    if data is not None:
                        envelope = SessionTelemetryEnvelope(**json.loads(data))
                    yield int(seq), envelope
            elif line.startswith(b"id:"):
                self._id = line[3:].strip()
            elif line.startswith(b"data:"):
                self._data = line[5:]


class TelemetryStreamState:
    """Where a stream is, and whether to connect again."""

    def __init__(self, params: Any) -> None:
        if isinstance(params, SessionTelemetryStreamParams):
            request = params
        else:
            request = SessionTelemetryStreamParams.model_validate(dict(params or {}))
        self._query = dump_request(request, SessionTelemetryStreamParams)
        self._reconnect = request.reconnect
        self._connected = False
        self._failures = 0

    def query(self) -> Dict[str, Any]:
        return self._query

    def timeout(self, connect_timeout: float) -> httpx.Timeout:
        return httpx.Timeout(connect_timeout, read=IDLE_TIMEOUT_SECONDS)

    def received(self, seq: int) -> None:
        self._query = {k: v for k, v in self._query.items() if k != "replay"}
        self._query["lastEventId"] = seq
        self._connected = True
        self._failures = 0

    def next_delay(
        self, error: Optional[HyperbrowserError], refused: bool = False
    ) -> Optional[float]:
        """Seconds to wait before connecting again, or None when the stream is
        over. Raises ``error`` when connecting again would not help."""
        if error is not None and (
            refused or not self._connected or not self._reconnect
        ):
            raise error
        if not self._reconnect:
            return None
        self._failures += 1
        if self._failures > MAX_FAILURES_IN_A_ROW:
            raise error or HyperbrowserError(
                "The API keeps closing the telemetry stream",
                retryable=True,
                service="control",
            )
        return min(RETRY_MIN_SECONDS * 2 ** (self._failures - 1), RETRY_MAX_SECONDS)


def is_refusal(status_code: int) -> bool:
    return 400 <= status_code < 500 and status_code != 429
