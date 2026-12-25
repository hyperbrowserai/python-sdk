from typing import Union
from urllib.parse import quote

from hyperbrowser.client._request import coerce_request, dump_request
from hyperbrowser.client._session_code import parse_code_response, raise_code_error
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models.session_code import (
    PlaywrightExecuteParams,
    PlaywrightExecuteResponse,
    ReplExecuteParams,
    ReplExecuteResponse,
)
from hyperbrowser.types.session_code import (
    PlaywrightExecuteParams as PlaywrightExecuteParamsDict,
    ReplExecuteParams as ReplExecuteParamsDict,
)

# On top of the code's own timeout, so the API and not the client decides when
# an outcome is unknown.
TIMEOUT_OVERHEAD_SECONDS = 35


class SessionPlaywrightManager:
    """Run Playwright code next to a session's browser. Not generally available yet."""

    def __init__(self, client):
        self._client = client

    async def execute(
        self,
        session_id: str,
        params: Union[PlaywrightExecuteParamsDict, PlaywrightExecuteParams],
    ) -> PlaywrightExecuteResponse:
        """Run code once. Variables do not carry over to the next call.

        Code that raises returns ``success=False`` instead of raising here. The
        request is never retried: an ``outcome_unknown`` error means the code may
        have run, so check the page before running it again.
        """
        request = coerce_request(params, PlaywrightExecuteParams)
        try:
            response = await self._client.transport.post(
                self._client._build_url(
                    f"/session/{quote(session_id, safe='')}/playwright/execute"
                ),
                data=dump_request(request, PlaywrightExecuteParams),
                timeout=max(
                    self._client.timeout,
                    request.timeout_seconds + TIMEOUT_OVERHEAD_SECONDS,
                ),
            )
        except HyperbrowserError as error:
            raise_code_error(error)
        return parse_code_response(PlaywrightExecuteResponse, response.data)


class SessionReplManager:
    """A JavaScript REPL next to a session's browser. Not generally available yet."""

    def __init__(self, client):
        self._client = client

    async def _post(self, session_id: str, body: dict, timeout_seconds: int):
        try:
            response = await self._client.transport.post(
                self._client._build_url(f"/session/{quote(session_id, safe='')}/repl"),
                data=body,
                timeout=max(
                    self._client.timeout, timeout_seconds + TIMEOUT_OVERHEAD_SECONDS
                ),
            )
        except HyperbrowserError as error:
            raise_code_error(error)
        return parse_code_response(ReplExecuteResponse, response.data)

    async def execute(
        self,
        session_id: str,
        params: Union[ReplExecuteParamsDict, ReplExecuteParams],
    ) -> ReplExecuteResponse:
        """Evaluate code in the REPL, which keeps its variables between calls.

        Code that raises returns ``success=False`` instead of raising here. The
        request is never retried: an ``outcome_unknown`` error means the code may
        have run.
        """
        request = coerce_request(params, ReplExecuteParams)
        return await self._post(
            session_id,
            dump_request(request, ReplExecuteParams),
            request.timeout_seconds,
        )

    async def reset(self, session_id: str) -> ReplExecuteResponse:
        """Start a fresh REPL, losing the current one's variables."""
        return await self._post(session_id, {"reset": True}, 60)
