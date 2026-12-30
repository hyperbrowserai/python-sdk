import time

import httpx
from typing import Optional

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
    MAX_REDIRECTS,
    REDIRECT_STATUSES,
    url_origin,
)


class SyncTransport(TransportStrategy):
    """Synchronous transport implementation using httpx"""

    def __init__(self, api_key: str):
        self.client = httpx.Client(headers={"x-api-key": api_key})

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
        try:
            kwargs = {}
            if timeout is not None:
                kwargs["timeout"] = timeout
            if files:
                response = self.client.post(url, data=data, files=files, **kwargs)
            else:
                response = self.client.post(url, json=data, **kwargs)
            return self._handle_response(response)
        except BaseException as e:
            raise normalize_network_error(
                e, "control", "Post request failed", request_context("POST", url)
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
        kwargs = {}
        if timeout is not None:
            kwargs["timeout"] = timeout
        failed_attempt = 1
        while True:
            try:
                response = self._get_following_redirects(
                    url, params, follow_redirects, kwargs
                )
                return self._handle_response(response)
            except BaseException as cause:
                error = normalize_network_error(
                    cause,
                    "control",
                    "Get request failed",
                    request_context("GET", url),
                )
                if not should_retry_get("GET", error, failed_attempt):
                    raise error
                time.sleep(get_retry_delay_seconds(failed_attempt))
                failed_attempt += 1

    def _get_following_redirects(
        self,
        url: str,
        params: Optional[dict],
        follow_redirects: bool,
        kwargs: dict,
    ) -> httpx.Response:
        response = self.client.get(
            url, params=params, follow_redirects=False, **kwargs
        )
        if not follow_redirects:
            return response
        return self._follow_redirects(response, kwargs)

    def _follow_redirects(
        self, response: httpx.Response, kwargs: dict
    ) -> httpx.Response:
        original_origin = url_origin(response.url)
        # Once the chain leaves the original origin the API key is never
        # re-attached, even for a later hop back to it. The client for hops on
        # a different origin carries no credentials at all: presigned download
        # URLs authorize themselves in the query string.
        left_origin = False
        # The credential-free client keeps this transport's timeout so a
        # redirect target cannot hang a request that had none of the library
        # defaults. Its explicit no-op auth keeps httpx from attaching
        # credentials the SDK never chose to send: .netrc entries (httpx
        # 0.23 applies them when no auth is set) and userinfo embedded in the
        # redirect URL.
        with httpx.Client(
            timeout=self.client.timeout, auth=httpx.Auth()
        ) as download_client:
            redirects = 0
            while True:
                if response.status_code not in REDIRECT_STATUSES:
                    return response
                location = response.headers.get("location")
                if not location:
                    return response
                redirects += 1
                if redirects > MAX_REDIRECTS:
                    raise HyperbrowserError(
                        # The query is dropped: presigned redirect targets
                        # authorize themselves there, and it must not reach
                        # error text or logs.
                        "Too many redirects while requesting {}".format(
                            str(response.url).split("?")[0]
                        ),
                        status_code=response.status_code,
                        response=response,
                        retryable=False,
                        service="control",
                    )
                next_url = response.url.join(location)
                if url_origin(next_url) != original_origin:
                    left_origin = True
                client = download_client if left_origin else self.client
                response = client.get(next_url, follow_redirects=False, **kwargs)

    def put(
        self,
        url: str,
        data: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        try:
            kwargs = {}
            if timeout is not None:
                kwargs["timeout"] = timeout
            response = self.client.put(url, json=data, **kwargs)
            return self._handle_response(response)
        except BaseException as e:
            raise normalize_network_error(
                e, "control", "Request failed", request_context("PUT", url)
            )

    def delete(
        self,
        url: str,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        try:
            kwargs = {}
            if timeout is not None:
                kwargs["timeout"] = timeout
            response = self.client.delete(url, **kwargs)
            return self._handle_response(response)
        except BaseException as e:
            raise normalize_network_error(
                e, "control", "Request failed", request_context("DELETE", url)
            )
