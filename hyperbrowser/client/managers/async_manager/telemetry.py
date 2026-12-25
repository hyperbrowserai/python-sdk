import asyncio
from typing import AsyncIterator, Optional, Union
from urllib.parse import quote

from hyperbrowser.client._request import dump_request
from hyperbrowser.models.telemetry import (
    OtlpDestinationDeleteResult,
    OtlpDestinationResponse,
    OtlpDestinationTestResult,
    SessionConsoleLogListParams,
    SessionConsoleLogListResponse,
    SessionNetworkCallListParams,
    SessionNetworkCallListResponse,
    SessionTelemetryEnvelope,
    SessionTelemetryListParams,
    SessionTelemetryListResponse,
    SessionTelemetryStreamParams,
    SetOtlpDestinationParams,
)
from hyperbrowser.sandbox_common import normalize_network_error, request_context
from hyperbrowser.telemetry_common import (
    DESTINATION_TEST_TIMEOUT_SECONDS,
    TelemetryFrameParser,
    TelemetryStreamState,
    is_refusal,
)
from hyperbrowser.types.telemetry import (
    SessionConsoleLogListParams as SessionConsoleLogListParamsDict,
    SessionNetworkCallListParams as SessionNetworkCallListParamsDict,
    SessionTelemetryListParams as SessionTelemetryListParamsDict,
    SessionTelemetryStreamParams as SessionTelemetryStreamParamsDict,
    SetOtlpDestinationParams as SetOtlpDestinationParamsDict,
)


class SessionTelemetryManager:
    """Live events of sessions created with ``telemetry_stream=True``."""

    def __init__(self, client):
        self._client = client

    def _url(self, session_id: str, suffix: str) -> str:
        return self._client._build_url(
            f"/session/{quote(session_id, safe='')}/telemetry/{suffix}"
        )

    async def stream(
        self,
        session_id: str,
        params: Optional[
            Union[SessionTelemetryStreamParamsDict, SessionTelemetryStreamParams]
        ] = None,
    ) -> AsyncIterator[SessionTelemetryEnvelope]:
        """Yield the session's events as they happen, until the session ends.

        Starts at new events; a session that has already closed is replayed
        from its oldest event still kept. A dropped connection is resumed
        without missing events, up to 10 failed attempts in a row.
        Without ``replay`` or ``last_event_id``, one that drops before the API
        has sent a position to resume from raises an error instead.
        """
        state = TelemetryStreamState(params)
        url = self._url(session_id, "stream")
        transport = self._client.transport
        while True:
            error = None
            refused = False
            try:
                async with transport.client.stream(
                    "GET",
                    url,
                    params=state.query(),
                    headers={"Accept": "text/event-stream"},
                    timeout=state.timeout(self._client.timeout),
                ) as response:
                    if response.status_code == 204:
                        # Nothing further will come.
                        return
                    if response.status_code != 200:
                        refused = is_refusal(response.status_code)
                        await response.aread()
                        await transport._handle_response(response)
                    state.opened()
                    parser = TelemetryFrameParser()
                    async for chunk in response.aiter_bytes():
                        for seq, envelope in parser.feed(chunk):
                            state.received(seq, envelope is not None)
                            if envelope is not None:
                                yield envelope
            except Exception as cause:
                # An event that can't be parsed would only be sent again.
                refused = refused or isinstance(cause, (ValueError, TypeError))
                error = normalize_network_error(
                    cause,
                    "control",
                    "Telemetry stream failed",
                    request_context("GET", url),
                )
            delay = state.next_delay(error, refused)
            if delay is None:
                return
            await asyncio.sleep(delay)

    async def list(
        self,
        session_id: str,
        params: Optional[
            Union[SessionTelemetryListParamsDict, SessionTelemetryListParams]
        ] = None,
    ) -> SessionTelemetryListResponse:
        """The session's most recent events, a page at a time."""
        response = await self._client.transport.get(
            self._url(session_id, "events"),
            params=dump_request(
                params if params is not None else {}, SessionTelemetryListParams
            ),
        )
        return SessionTelemetryListResponse(**response.data)


class SessionConsoleLogsManager:
    """Console output of sessions created with ``enable_log_capture``."""

    def __init__(self, client):
        self._client = client

    async def list(
        self,
        session_id: str,
        params: Optional[
            Union[SessionConsoleLogListParamsDict, SessionConsoleLogListParams]
        ] = None,
    ) -> SessionConsoleLogListResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{quote(session_id, safe='')}/console"),
            params=dump_request(
                params if params is not None else {}, SessionConsoleLogListParams
            ),
        )
        return SessionConsoleLogListResponse(**response.data)


class SessionNetworkCallsManager:
    """Network calls of sessions created with ``enable_log_capture``."""

    def __init__(self, client):
        self._client = client

    async def list(
        self,
        session_id: str,
        params: Optional[
            Union[SessionNetworkCallListParamsDict, SessionNetworkCallListParams]
        ] = None,
    ) -> SessionNetworkCallListResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{quote(session_id, safe='')}/network"),
            params=dump_request(
                params if params is not None else {}, SessionNetworkCallListParams
            ),
        )
        return SessionNetworkCallListResponse(**response.data)


class TelemetryDestinationManager:
    """The team's OpenTelemetry destination. A team has one."""

    def __init__(self, client):
        self._client = client
        self._url = client._build_url("/telemetry/destination")

    async def get(self) -> OtlpDestinationResponse:
        """``destination`` is None when none is set."""
        response = await self._client.transport.get(self._url)
        return OtlpDestinationResponse(**response.data)

    async def set(
        self,
        params: Union[SetOtlpDestinationParamsDict, SetOtlpDestinationParams],
    ) -> OtlpDestinationResponse:
        """Create the destination, or replace it."""
        response = await self._client.transport.put(
            self._url, data=dump_request(params, SetOtlpDestinationParams)
        )
        return OtlpDestinationResponse(**response.data)

    async def delete(self) -> OtlpDestinationDeleteResult:
        """Delete the destination; sessions stop being exported."""
        response = await self._client.transport.delete(self._url)
        return OtlpDestinationDeleteResult(**response.data)

    async def test(self) -> OtlpDestinationTestResult:
        """Send one test log and one test trace the way a session's telemetry
        is sent. A destination that refuses them is reported in the result,
        not raised."""
        response = await self._client.transport.post(
            f"{self._url}/test",
            timeout=max(self._client.timeout, DESTINATION_TEST_TIMEOUT_SECONDS),
        )
        return OtlpDestinationTestResult(**response.data)


class TelemetryManager:
    """Export of session telemetry over OpenTelemetry."""

    def __init__(self, client):
        self.destination = TelemetryDestinationManager(client)
