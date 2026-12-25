import asyncio
import time
from typing import Optional, Union
from urllib.parse import quote

from hyperbrowser.client._request import dump_request
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models.session import (
    AddVideoRecordingMarkerParams,
    ListVideoRecordingsResponse,
    StartVideoRecordingParams,
    VideoRecording,
    VideoRecordingMarker,
)
from hyperbrowser.types import (
    AddVideoRecordingMarkerParams as AddVideoRecordingMarkerParamsDict,
    StartVideoRecordingParams as StartVideoRecordingParamsDict,
)

# Starting waits for the first frame.
MIN_REQUEST_TIMEOUT_SECONDS = 30
MIN_DOWNLOAD_TIMEOUT_SECONDS = 600
MIN_POLL_TIMEOUT_SECONDS = 1


class SessionVideoRecordingsManager:
    """Record any part of a browser session to an MP4, and mark moments in it."""

    def __init__(self, client):
        self._client = client

    def _url(self, session_id: str, suffix: str = "") -> str:
        return self._client._build_url(
            f"/session/{quote(session_id, safe='')}/video-recordings{suffix}"
        )

    def _recording_url(
        self, session_id: str, recording_id: str, suffix: str = ""
    ) -> str:
        return self._url(session_id, f"/{quote(recording_id, safe='')}{suffix}")

    def _timeout(self) -> float:
        return max(self._client.timeout, MIN_REQUEST_TIMEOUT_SECONDS)

    async def start(
        self,
        session_id: str,
        params: Optional[
            Union[StartVideoRecordingParamsDict, StartVideoRecordingParams]
        ] = None,
    ) -> VideoRecording:
        """Start a recording.

        It runs until it is stopped, reaches max_duration_seconds, or the session
        ends, and is saved in each case. Never automatically retried: a lost
        response may mean that it started.
        """
        response = await self._client.transport.post(
            self._url(session_id),
            data=(
                {}
                if params is None
                else dump_request(params, StartVideoRecordingParams)
            ),
            timeout=self._timeout(),
        )
        return VideoRecording(**response.data)

    async def stop(self, session_id: str, recording_id: str) -> VideoRecording:
        """Stop a recording and save it.

        Returns while the MP4 is being saved; use wait_until_complete to wait for
        it. Stopping it again is harmless.
        """
        response = await self._client.transport.post(
            self._recording_url(session_id, recording_id, "/stop"),
            data={},
            timeout=self._timeout(),
        )
        return VideoRecording(**response.data)

    async def get(self, session_id: str, recording_id: str) -> VideoRecording:
        """Get a recording with its markers and, once completed, a link to the MP4."""
        response = await self._client.transport.get(
            self._recording_url(session_id, recording_id)
        )
        return VideoRecording(**response.data)

    async def list(self, session_id: str) -> ListVideoRecordingsResponse:
        """List the session's recordings, newest first."""
        response = await self._client.transport.get(self._url(session_id))
        return ListVideoRecordingsResponse(**response.data)

    async def add_marker(
        self,
        session_id: str,
        recording_id: str,
        params: Union[AddVideoRecordingMarkerParamsDict, AddVideoRecordingMarkerParams],
    ) -> VideoRecordingMarker:
        """Name this moment of a running recording.

        Markers become chapters of an on-demand recording's MP4. Pass the
        session's video_recording_id to mark the whole-session video.
        """
        response = await self._client.transport.post(
            self._recording_url(session_id, recording_id, "/markers"),
            data=dump_request(params, AddVideoRecordingMarkerParams),
            timeout=self._timeout(),
        )
        return VideoRecordingMarker(**response.data)

    async def download(self, session_id: str, recording_id: str) -> bytes:
        """Download a completed recording's MP4."""
        response = await self._client.transport.get(
            self._recording_url(session_id, recording_id, "/download"),
            timeout=max(self._client.timeout, MIN_DOWNLOAD_TIMEOUT_SECONDS),
            raw=True,
        )
        return response.data

    async def delete(self, session_id: str, recording_id: str) -> None:
        """Delete a saved recording and its markers.

        The whole-session video can't be deleted here.
        """
        await self._client.transport.delete(
            self._recording_url(session_id, recording_id), timeout=self._timeout()
        )

    async def wait_until_complete(
        self,
        session_id: str,
        recording_id: str,
        timeout_seconds: float = 120,
        poll_interval_seconds: float = 1,
    ) -> VideoRecording:
        """Wait for a stopped recording to be saved.

        Returns when its status is "completed" or "failed", so check which.
        Raises HyperbrowserError when timeout_seconds passes first.
        """
        late = (
            f"Recording {recording_id} was not saved within {timeout_seconds} seconds"
        )
        status = "unknown"
        deadline = time.monotonic() + timeout_seconds
        while True:
            # A slow request must not outlast the wait by its own long timeout.
            remaining = max(deadline - time.monotonic(), MIN_POLL_TIMEOUT_SECONDS)
            try:
                response = await self._client.transport.get(
                    self._recording_url(session_id, recording_id),
                    timeout=min(self._timeout(), remaining),
                )
            except HyperbrowserError as error:
                if error.retryable and time.monotonic() >= deadline:
                    raise HyperbrowserError(
                        f"{late} (status: {status})", original_error=error
                    ) from error
                raise
            recording = VideoRecording(**response.data)
            status = recording.status
            if status in ("completed", "failed"):
                return recording
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise HyperbrowserError(f"{late} (status: {status})")
            await asyncio.sleep(min(poll_interval_seconds, remaining))
