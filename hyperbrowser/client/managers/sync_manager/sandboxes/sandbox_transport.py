import json
import socket
import threading
from typing import Any, Callable, Dict, Iterator, Optional

import httpx

from .....exceptions import HyperbrowserError
from .....sandbox_common import (
    RuntimeConnection,
    build_headers,
    ensure_response_ok,
    normalize_network_error,
    parse_json_response,
    request_context,
    resolve_runtime_transport_target,
)
from .....transport.runtime_http import RuntimeHTTP
from ...sandboxes.shared import (
    PROCESS_STREAM_IDLE_TIMEOUT_SECONDS,
    _build_query_path,
    _is_replayable_http_content,
    without_body,
)


class _OwnedStream(httpx.SyncByteStream):
    """Knows whether a response body still owns its connection. Closing the body
    returns the connection to the pool, where another request may take it."""

    def __init__(self, stream):
        self._stream = stream
        self._lock = threading.Lock()
        self._released = False

    def __iter__(self):
        yield from self._stream

    def close(self) -> None:
        with self._lock:
            self._released = True
        self._stream.close()

    def shutdown(self, sock: Optional[socket.socket]) -> None:
        with self._lock:
            if sock is not None and not self._released:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


class RuntimeTransport:
    def __init__(
        self,
        resolve_connection,
        timeout: float = 30.0,
        runtime_proxy_override: Optional[str] = None,
        http: Optional[RuntimeHTTP] = None,
    ):
        self._resolve_connection = resolve_connection
        self._timeout = timeout
        self._runtime_proxy_override = runtime_proxy_override
        self._http = http or RuntimeHTTP()

    @property
    def epoch(self) -> int:
        return self._http.epoch

    def request_json(
        self,
        path: str,
        *,
        method: str = "GET",
        params: Optional[Dict[str, object]] = None,
        json_body: Optional[Dict[str, object]] = None,
        content: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        request_timeout: Optional[float] = None,
    ):
        response = self._request(
            path,
            method=method,
            params=params,
            json_body=json_body,
            content=content,
            headers=headers,
            request_timeout=request_timeout,
        )
        return parse_json_response(response, "runtime")

    def request_bytes(
        self,
        path: str,
        *,
        method: str = "GET",
        params: Optional[Dict[str, object]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> bytes:
        response = self._request(path, method=method, params=params, headers=headers)
        return response.content

    def stream_bytes(
        self,
        path: str,
        *,
        method: str = "GET",
        params: Optional[Dict[str, object]] = None,
        headers: Optional[Dict[str, str]] = None,
        chunk_size: int = 65536,
    ) -> Iterator[bytes]:
        response = self._open_binary_stream(
            path,
            method=method,
            params=params,
            headers=headers,
        )
        try:
            for chunk in response.iter_bytes(chunk_size=chunk_size):
                if chunk:
                    yield chunk
        finally:
            response.close()

    def stream_sse(
        self,
        path: str,
        params: Optional[Dict[str, object]] = None,
        *,
        method: str = "GET",
        json_body: Optional[Dict[str, object]] = None,
        on_open: Optional[Callable] = None,
        on_activity: Optional[Callable[[], None]] = None,
    ) -> Iterator[Dict[str, object]]:
        response = self._open_stream(
            path, params=params, method=method, json_body=json_body
        )
        if on_open is not None:
            network = response.extensions.get("network_stream")
            stream = _OwnedStream(response.stream)
            response.stream = stream

            def disconnect():
                # close() alone need not interrupt a recv() on another thread.
                if network is not None:
                    stream.shutdown(network.get_extra_info("socket"))
                response.close()

            on_open(disconnect)
        event_name = "message"
        event_id = None
        data_lines = []

        def flush_event():
            nonlocal event_name, event_id, data_lines
            if not data_lines and event_name == "message" and event_id is None:
                return None

            raw_data = "\n".join(data_lines)
            data = raw_data
            if raw_data:
                try:
                    data = json.loads(raw_data)
                except json.JSONDecodeError:
                    data = raw_data

            event = {
                "event": event_name,
                "data": data,
                "id": event_id,
            }
            event_name = "message"
            event_id = None
            data_lines = []
            return event

        try:
            if on_activity is not None:
                on_activity()  # The headers arrived.
            for line in response.iter_lines():
                if on_activity is not None:
                    on_activity()
                # HTTPX < 0.24 includes line terminators in iter_lines().
                line = line.rstrip("\r\n")
                if line == "":
                    event = flush_event()
                    if event is not None:
                        yield event
                    continue

                if line.startswith(":"):
                    continue

                if ":" in line:
                    field, value = line.split(":", 1)
                    value = value.lstrip(" ")
                else:
                    field, value = line, ""

                if field == "event":
                    event_name = value or "message"
                elif field == "data":
                    data_lines.append(value)
                elif field == "id":
                    event_id = value

            # An event without its closing blank line was cut off. Drop it, as
            # the SSE specification says, so that a resumed stream repeats it.
        finally:
            response.close()

    def _request(
        self,
        path: str,
        *,
        method: str = "GET",
        params: Optional[Dict[str, object]] = None,
        json_body: Optional[Dict[str, object]] = None,
        content: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        allow_refresh: bool = True,
        request_timeout: Optional[float] = None,
    ) -> httpx.Response:
        connection = self._resolve_connection(False)
        response = self._send(
            connection,
            path,
            method=method,
            params=params,
            json_body=json_body,
            content=content,
            headers=headers,
            request_timeout=request_timeout,
        )

        if response.status_code == 401 and allow_refresh:
            response.close()
            if not _is_replayable_http_content(content):
                return ensure_response_ok(
                    response,
                    "runtime",
                    "Runtime token expired during a streaming request; retry with a fresh stream.",
                )
            refreshed = self._resolve_connection(True)
            retry = self._send(
                refreshed,
                path,
                method=method,
                params=params,
                json_body=json_body,
                content=content,
                headers=headers,
                request_timeout=request_timeout,
            )
            return ensure_response_ok(retry, "runtime")

        return ensure_response_ok(response, "runtime")

    def _open_stream(
        self,
        path: str,
        *,
        params: Optional[Dict[str, object]] = None,
        allow_refresh: bool = True,
        method: str = "GET",
        json_body: Optional[Dict[str, object]] = None,
    ):
        connection = self._resolve_connection(False)
        response = self._send_stream(
            connection, path, params=params, method=method, json_body=json_body
        )
        if response.status_code == 401 and allow_refresh:
            response.close()
            refreshed = self._resolve_connection(True)
            response = self._send_stream(
                refreshed, path, params=params, method=method, json_body=json_body
            )

        try:
            if not response.is_success:
                try:
                    response.read()
                except httpx.TransportError:
                    # The status says enough, and must not be lost.
                    response = without_body(response)
            ensure_response_ok(response, "runtime")
            if method == "POST" and "text/event-stream" not in response.headers.get(
                "content-type", ""
            ):
                raise HyperbrowserError(
                    "Receiver does not support streaming command start; update the receiver. The command may have started; do not retry it automatically.",
                    code="streaming_not_supported",
                    service="runtime",
                )
            if "text/event-stream" in response.headers.get("content-type", ""):
                # HTTPX passes this timeout extension through to body reads.
                # Change it before reading the body, after response headers have
                # arrived under the ordinary request timeout. Heartbeats reset
                # this idle timeout independently of the command's deadline.
                response.request.extensions["timeout"]["read"] = (
                    PROCESS_STREAM_IDLE_TIMEOUT_SECONDS
                )
        except BaseException:
            response.close()
            raise
        return response

    def _open_binary_stream(
        self,
        path: str,
        *,
        method: str = "GET",
        params: Optional[Dict[str, object]] = None,
        headers: Optional[Dict[str, str]] = None,
        allow_refresh: bool = True,
    ):
        connection = self._resolve_connection(False)
        response = self._send_binary_stream(
            connection,
            path,
            method=method,
            params=params,
            headers=headers,
        )
        if response.status_code == 401 and allow_refresh:
            response.close()
            refreshed = self._resolve_connection(True)
            response = self._send_binary_stream(
                refreshed,
                path,
                method=method,
                params=params,
                headers=headers,
            )

        if not response.is_success:
            response.read()
        ensure_response_ok(response, "runtime")
        return response

    def _send(
        self,
        connection: RuntimeConnection,
        path: str,
        *,
        method: str,
        params: Optional[Dict[str, object]],
        json_body: Optional[Dict[str, object]],
        content: Optional[Any],
        headers: Optional[Dict[str, str]],
        request_timeout: Optional[float] = None,
    ) -> httpx.Response:
        request_path = _build_query_path(path, params)
        target = resolve_runtime_transport_target(
            connection.base_url,
            request_path,
            self._runtime_proxy_override,
        )
        merged_headers = build_headers(connection.token, headers, target.host_header)

        try:
            response = self._http.client.request(
                method,
                target.url,
                headers=merged_headers,
                json=json_body,
                content=content,
                timeout=self._timeout if request_timeout is None else request_timeout,
            )
        except BaseException as error:
            raise normalize_network_error(
                error,
                "runtime",
                "Unknown runtime request error",
                request_context(method, path),
            )

        return response

    def _send_binary_stream(
        self,
        connection: RuntimeConnection,
        path: str,
        *,
        method: str,
        params: Optional[Dict[str, object]],
        headers: Optional[Dict[str, str]],
    ):
        request_path = _build_query_path(path, params)
        target = resolve_runtime_transport_target(
            connection.base_url,
            request_path,
            self._runtime_proxy_override,
        )
        merged_headers = build_headers(connection.token, headers, target.host_header)
        client = self._http.client

        try:
            request = client.build_request(
                method, target.url, headers=merged_headers, timeout=self._timeout
            )
            response = client.send(request, stream=True)
            return response
        except BaseException as error:
            raise normalize_network_error(
                error,
                "runtime",
                "Unknown runtime request error",
                request_context(method, path),
            )

    def _send_stream(
        self,
        connection: RuntimeConnection,
        path: str,
        *,
        params: Optional[Dict[str, object]],
        method: str = "GET",
        json_body: Optional[Dict[str, object]] = None,
    ):
        request_path = _build_query_path(path, params)
        target = resolve_runtime_transport_target(
            connection.base_url,
            request_path,
            self._runtime_proxy_override,
        )
        headers = build_headers(
            connection.token,
            {"Accept": "text/event-stream"},
            target.host_header,
        )
        client = self._http.client

        try:
            request = client.build_request(
                method,
                target.url,
                headers=headers,
                json=json_body,
                timeout=self._timeout,
            )
            response = client.send(request, stream=True)
            return response
        except BaseException as error:
            raise normalize_network_error(
                error,
                "runtime",
                "Unknown runtime request error",
                request_context(method, path),
            )
