import time

import httpx
from typing import Any, Dict, Optional

from hyperbrowser.control_auth import coerce_transport_auth
from hyperbrowser.exceptions import HyperbrowserError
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
from .base import (
    TransportStrategy,
    APIResponse,
    is_request_replayable,
    retry_oauth_unauthorized,
)


class SyncTransport(TransportStrategy):
    """Synchronous transport implementation using httpx"""

    def __init__(self, auth):
        self.auth = coerce_transport_auth(auth)
        self.client = httpx.Client()

    def _handle_response(self, response: httpx.Response) -> APIResponse:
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

    def close(self) -> None:
        self.client.close()

    def post(
        self,
        url: str,
        data: Optional[dict] = None,
        files: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        return self._request(
            "POST",
            url,
            json_data=None if files else data,
            data=data if files else None,
            files=files,
            timeout=timeout,
            replayable=is_request_replayable(files),
            default_error_message="Post request failed",
        )

    def get(
        self,
        url: str,
        params: Optional[dict] = None,
        follow_redirects: bool = False,
        *,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        return self._request(
            "GET",
            url,
            params=params,
            follow_redirects=follow_redirects,
            timeout=timeout,
            default_error_message="Get request failed",
        )

    def put(
        self,
        url: str,
        data: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        return self._request(
            "PUT",
            url,
            json_data=data,
            timeout=timeout,
            default_error_message="Request failed",
        )

    def delete(
        self,
        url: str,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        return self._request(
            "DELETE",
            url,
            timeout=timeout,
            default_error_message="Request failed",
        )

    def send_authenticated(
        self,
        method: str,
        url: str,
        *,
        params: Optional[dict] = None,
        json: Optional[Any] = None,
        timeout: Optional[float] = None,
        follow_redirects: bool = False,
    ) -> httpx.Response:
        return self._exchange(
            method,
            url,
            params=params,
            json_data=json,
            timeout=timeout,
            follow_redirects=follow_redirects,
        )

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[dict] = None,
        json_data: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[Any] = None,
        timeout: Optional[float] = None,
        follow_redirects: bool = False,
        replayable: bool = True,
        default_error_message: str = "Request failed",
    ) -> APIResponse:
        failed_attempt = 1
        while True:
            try:
                response = self._exchange(
                    method,
                    url,
                    params=params,
                    json_data=json_data,
                    data=data,
                    files=files,
                    timeout=timeout,
                    follow_redirects=follow_redirects,
                    replayable=replayable,
                )
                return self._handle_response(response)
            except BaseException as cause:
                error = normalize_network_error(
                    cause,
                    "control",
                    default_error_message,
                    request_context(method, url),
                )
                if not should_retry_get(method, error, failed_attempt):
                    raise error
                time.sleep(get_retry_delay_seconds(failed_attempt))
                failed_attempt += 1

    def _exchange(
        self,
        method: str,
        url: str,
        *,
        params: Optional[dict] = None,
        json_data: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[Any] = None,
        timeout: Optional[float] = None,
        follow_redirects: bool = False,
        replayable: bool = True,
    ) -> httpx.Response:
        auth_headers, access_token = self.auth.authorize_headers()

        def send(headers: Dict[str, str]) -> httpx.Response:
            return self._send(
                method,
                url,
                params=params,
                json_data=json_data,
                data=data,
                files=files,
                auth_headers=headers,
                timeout=timeout,
                follow_redirects=follow_redirects,
            )

        return retry_oauth_unauthorized(
            self.auth,
            send(auth_headers),
            access_token=access_token,
            replayable=replayable,
            authorize=self.auth.authorize_headers,
            send=send,
            close_response=lambda response: response.close(),
        )

    def _send(
        self,
        method: str,
        url: str,
        *,
        params: Optional[dict],
        json_data: Optional[Any],
        data: Optional[Any],
        files: Optional[Any],
        auth_headers: Dict[str, str],
        timeout: Optional[float],
        follow_redirects: bool,
    ) -> httpx.Response:
        kwargs: Dict[str, Any] = {
            "headers": auth_headers,
            "follow_redirects": follow_redirects,
        }
        if params is not None:
            kwargs["params"] = params
        if timeout is not None:
            kwargs["timeout"] = timeout
        if json_data is not None:
            kwargs["json"] = json_data
        if data is not None:
            kwargs["data"] = data
        if files is not None:
            kwargs["files"] = files
        return self.client.request(method, url, **kwargs)
