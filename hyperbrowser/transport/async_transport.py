import asyncio
import os
import ssl
import httpx
from typing import Optional

from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.tls import (
    TLS_POLICY_ENV_VAR,
    TLSHandshakeCallback,
    TLSPolicyInput,
    apply_tls_policy,
    build_httpx_tls_event_hooks,
    build_ssl_context,
)
from hyperbrowser.sandbox_common import (
    RETRYABLE_STATUS_CODES,
    error_payload_code,
    error_payload_message,
    error_payload_retryable,
    get_request_id,
    get_retry_delay_seconds,
    normalize_network_error,
    request_context,
    should_retry_get,
)
from .base import TransportStrategy, APIResponse


class AsyncTransport(TransportStrategy):
    """Asynchronous transport implementation using httpx"""

    def __init__(
        self,
        api_key: str,
        *,
        tls_policy: Optional[TLSPolicyInput] = None,
        ssl_context: Optional[ssl.SSLContext] = None,
        log_tls: Optional[bool] = None,
        on_tls_handshake: Optional[TLSHandshakeCallback] = None,
    ):
        self._closed = True
        if ssl_context is not None:
            has_policy = tls_policy is not None or bool(
                os.environ.get(TLS_POLICY_ENV_VAR, "").strip()
            )
            ctx = (
                apply_tls_policy(ssl_context, tls_policy) if has_policy else ssl_context
            )
        else:
            ctx = build_ssl_context(tls_policy)
        self.ssl_context = ctx
        self.client = httpx.AsyncClient(
            headers={"x-api-key": api_key},
            verify=ctx,
            event_hooks=build_httpx_tls_event_hooks(
                log_tls=log_tls,
                on_tls_handshake=on_tls_handshake,
                is_async=True,
            ),
        )
        self._closed = False

    async def close(self) -> None:
        if not self._closed:
            self._closed = True
            await self.client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    def __del__(self):
        if not self._closed:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    loop.create_task(self.client.aclose())
                else:
                    loop.run_until_complete(self.client.aclose())
            except Exception:
                pass

    async def _handle_response(self, response: httpx.Response) -> APIResponse:
        try:
            response.raise_for_status()
            try:
                if not response.content:
                    return APIResponse.from_status(response.status_code)
                return APIResponse(response.json())
            except httpx.DecodingError as e:
                if response.status_code >= 400:
                    raise HyperbrowserError(
                        response.text or "Unknown error occurred",
                        status_code=response.status_code,
                        response=response,
                        original_error=e,
                        request_id=get_request_id(response),
                        retryable=response.status_code in RETRYABLE_STATUS_CODES,
                        service="control",
                    )
                return APIResponse.from_status(response.status_code)
        except httpx.HTTPStatusError as e:
            error_data = None
            try:
                error_data = response.json()
                message = error_data.get("message") or error_data.get("error") or str(e)
                message = error_payload_message(error_data, message)
            except Exception:
                message = str(e)
            raise HyperbrowserError(
                message,
                code=error_payload_code(error_data),
                details=error_data,
                status_code=response.status_code,
                response=response,
                original_error=e,
                request_id=get_request_id(response),
                retryable=error_payload_retryable(error_data, response.status_code),
                service="control",
            )
        except httpx.RequestError as e:
            req = getattr(response, "_request", None) or getattr(e, "_request", None)
            raise normalize_network_error(
                e,
                "control",
                "Request failed",
                request_context(
                    req.method if req is not None else None,
                    str(req.url) if req is not None else None,
                ),
            )

    async def post(
        self,
        url: str,
        data: Optional[dict] = None,
        files: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        try:
            kwargs = {}
            if timeout is not None:
                kwargs["timeout"] = timeout
            if files:
                response = await self.client.post(url, data=data, files=files, **kwargs)
            else:
                response = await self.client.post(url, json=data, **kwargs)
            return await self._handle_response(response)
        except BaseException as e:
            raise normalize_network_error(
                e, "control", "Post request failed", request_context("POST", url)
            )

    async def get(
        self,
        url: str,
        params: Optional[dict] = None,
        follow_redirects: bool = False,
        *,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        kwargs = {}
        if timeout is not None:
            kwargs["timeout"] = timeout
        failed_attempt = 1
        while True:
            try:
                response = await self.client.get(
                    url, params=params, follow_redirects=follow_redirects, **kwargs
                )
                return await self._handle_response(response)
            except BaseException as cause:
                error = normalize_network_error(
                    cause,
                    "control",
                    "Get request failed",
                    request_context("GET", url),
                )
                if not should_retry_get("GET", error, failed_attempt):
                    raise error
                await asyncio.sleep(get_retry_delay_seconds(failed_attempt))
                failed_attempt += 1

    async def put(
        self,
        url: str,
        data: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        try:
            kwargs = {}
            if timeout is not None:
                kwargs["timeout"] = timeout
            response = await self.client.put(url, json=data, **kwargs)
            return await self._handle_response(response)
        except BaseException as e:
            raise normalize_network_error(
                e, "control", "Request failed", request_context("PUT", url)
            )

    async def delete(
        self,
        url: str,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        try:
            kwargs = {}
            if timeout is not None:
                kwargs["timeout"] = timeout
            response = await self.client.delete(url, **kwargs)
            return await self._handle_response(response)
        except BaseException as e:
            raise normalize_network_error(
                e, "control", "Request failed", request_context("DELETE", url)
            )
