"""Redirect safety tests for the sync and async transports.

The transports follow redirects manually: a redirect to a different origin
must never receive the API key (presigned download URLs authorize
themselves in the query string), while same-origin redirects keep it.
"""

import asyncio
import http.server
import json
import re
import threading
import time
from typing import Callable, List, Tuple

import httpx
import pytest

from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.transport.async_transport import AsyncTransport
from hyperbrowser.transport.base import MAX_REDIRECTS
from hyperbrowser.transport.sync import SyncTransport

API_KEY = "secret-test-api-key"

HandlerResult = Tuple[str, int, object]


class LoopbackServer:
    """A local HTTP server that records every request it serves.

    `handle(method, path)` returns either ("redirect", status, location) or
    ("json", status, payload).
    """

    def __init__(self, handle: Callable[[str, str], HandlerResult]):
        recorded: List[dict] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self._serve()

            def do_POST(self):
                self._serve()

            def _serve(self):
                length = int(self.headers.get("content-length") or 0)
                recorded.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "api_key": self.headers.get("x-api-key"),
                        "authorization": self.headers.get("Authorization"),
                        "body": self.rfile.read(length) if length else b"",
                    }
                )
                kind, status, payload = handle(self.command, self.path)
                if kind == "redirect":
                    self.send_response(status)
                    self.send_header("Location", str(payload))
                    self.end_headers()
                else:
                    encoded = json.dumps(payload).encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(encoded)))
                    self.end_headers()
                    self.wfile.write(encoded)

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.requests = recorded
        self.url = "http://127.0.0.1:{}".format(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def make_server():
    servers: List[LoopbackServer] = []

    def _make(handle):
        server = LoopbackServer(handle)
        servers.append(server)
        return server

    yield _make
    for server in servers:
        server.close()


def not_found(method: str, path: str) -> HandlerResult:
    return ("json", 404, {"message": "not found"})


def make_hop_handler():
    """/start-short ends after exactly MAX_REDIRECTS hops; /start-long needs
    one more."""

    def handle(method: str, path: str) -> HandlerResult:
        if path == "/start-short":
            return ("redirect", 302, "/h1")
        if path == "/start-long":
            return ("redirect", 302, "/g1")
        short = re.match(r"^/h(\d)$", path)
        if short:
            hop = int(short.group(1))
            if hop < MAX_REDIRECTS:
                return ("redirect", 302, "/h{}".format(hop + 1))
            return ("json", 200, {"hops": hop})
        long = re.match(r"^/g(\d)$", path)
        if long:
            hop = int(long.group(1))
            if hop < MAX_REDIRECTS + 1:
                return ("redirect", 302, "/g{}".format(hop + 1))
            return ("json", 200, {"hops": hop})
        return not_found(method, path)

    return handle


def test_sync_redirect_chain_of_exactly_five_succeeds_six_is_refused(make_server):
    origin = make_server(make_hop_handler())
    transport = SyncTransport(API_KEY)
    try:
        response = transport.get(origin.url + "/start-short", None, True)
        with pytest.raises(HyperbrowserError) as excinfo:
            transport.get(origin.url + "/start-long", None, True)
    finally:
        transport.close()

    # The last followed response is checked, so exactly MAX_REDIRECTS hops
    # still succeed.
    assert response.data == {"hops": MAX_REDIRECTS}
    assert "Too many redirects" in str(excinfo.value)
    assert excinfo.value.retryable is False
    # The original request plus MAX_REDIRECTS follows, then the cap.
    assert len(origin.requests) == 2 * (MAX_REDIRECTS + 1)


def test_async_redirect_chain_of_exactly_five_succeeds_six_is_refused(make_server):
    origin = make_server(make_hop_handler())

    async def run():
        transport = AsyncTransport(API_KEY)
        try:
            return await transport.get(origin.url + "/start-short", None, True)
        finally:
            await transport.close()

    response = asyncio.run(run())

    async def refuse():
        transport = AsyncTransport(API_KEY)
        try:
            await transport.get(origin.url + "/start-long", None, True)
        finally:
            await transport.close()

    with pytest.raises(HyperbrowserError) as excinfo:
        asyncio.run(refuse())

    assert response.data == {"hops": MAX_REDIRECTS}
    assert "Too many redirects" in str(excinfo.value)
    assert excinfo.value.retryable is False
    assert len(origin.requests) == 2 * (MAX_REDIRECTS + 1)


def test_sync_cross_origin_hop_gets_no_credentials_from_the_redirect_url(make_server):
    def origin_handle(method: str, path: str) -> HandlerResult:
        if path == "/session/s_1/recording":
            # Credentials embedded in the redirect target are not credentials
            # the SDK chose to send; httpx would turn them into a Basic
            # Authorization header without the explicit no-op auth.
            return (
                "redirect",
                302,
                target.url.replace("http://", "http://leakme:secret@")
                + "/presigned/recording.json",
            )
        return not_found(method, path)

    def target_handle(method: str, path: str) -> HandlerResult:
        return ("json", 200, [{"type": 0, "data": {}}])

    target = make_server(target_handle)
    origin = make_server(origin_handle)
    transport = SyncTransport(API_KEY)
    try:
        response = transport.get(origin.url + "/session/s_1/recording", None, True)
    finally:
        transport.close()

    assert response.data == [{"type": 0, "data": {}}]
    assert len(target.requests) == 1
    assert target.requests[0]["api_key"] is None
    assert target.requests[0]["authorization"] is None


def test_async_cross_origin_hop_gets_no_credentials_from_the_redirect_url(make_server):
    def origin_handle(method: str, path: str) -> HandlerResult:
        if path == "/session/s_1/recording":
            return (
                "redirect",
                302,
                target.url.replace("http://", "http://leakme:secret@")
                + "/presigned/recording.json",
            )
        return not_found(method, path)

    def target_handle(method: str, path: str) -> HandlerResult:
        return ("json", 200, [{"type": 0, "data": {}}])

    target = make_server(target_handle)
    origin = make_server(origin_handle)

    async def run():
        transport = AsyncTransport(API_KEY)
        try:
            return await transport.get(origin.url + "/session/s_1/recording", None, True)
        finally:
            await transport.close()

    response = asyncio.run(run())

    assert response.data == [{"type": 0, "data": {}}]
    assert len(target.requests) == 1
    assert target.requests[0]["api_key"] is None
    assert target.requests[0]["authorization"] is None


def test_sync_cross_origin_hops_keep_the_transport_timeout(make_server):
    def origin_handle(method: str, path: str) -> HandlerResult:
        if path == "/session/s_1/recording":
            return ("redirect", 302, target.url + "/presigned/recording.json")
        return not_found(method, path)

    def target_handle(method: str, path: str) -> HandlerResult:
        time.sleep(2)
        return ("json", 200, {})

    target = make_server(target_handle)
    origin = make_server(origin_handle)
    transport = SyncTransport(API_KEY)
    # The timeout is configured on the transport's client, not per request,
    # so the credential-free redirect client must inherit it; with the httpx
    # default (5s) this test would take seconds instead of a fraction of one.
    transport.client.timeout = httpx.Timeout(0.4)
    try:
        started = time.monotonic()
        with pytest.raises(httpx.TimeoutException):
            transport._get_following_redirects(
                origin.url + "/session/s_1/recording", None, True, {}
            )
        elapsed = time.monotonic() - started
    finally:
        transport.close()

    assert elapsed < 1.5


def test_async_cross_origin_hops_keep_the_transport_timeout(make_server):
    def origin_handle(method: str, path: str) -> HandlerResult:
        if path == "/session/s_1/recording":
            return ("redirect", 302, target.url + "/presigned/recording.json")
        return not_found(method, path)

    def target_handle(method: str, path: str) -> HandlerResult:
        time.sleep(2)
        return ("json", 200, {})

    target = make_server(target_handle)
    origin = make_server(origin_handle)

    async def run():
        transport = AsyncTransport(API_KEY)
        transport.client.timeout = httpx.Timeout(0.4)
        try:
            await transport._get_following_redirects(
                origin.url + "/session/s_1/recording", None, True, {}
            )
        finally:
            await transport.close()

    started = time.monotonic()
    with pytest.raises(httpx.TimeoutException):
        asyncio.run(run())
    elapsed = time.monotonic() - started

    assert elapsed < 1.5


def test_sync_cross_origin_redirect_never_forwards_api_key(make_server):
    target = make_server(
        lambda method, path: ("json", 200, [{"type": 0, "data": {}}])
        if path == "/presigned/recording.json"
        else not_found(method, path)
    )
    origin = make_server(
        lambda method, path: ("redirect", 302, target.url + "/presigned/recording.json")
        if path == "/session/s_1/recording"
        else not_found(method, path)
    )
    transport = SyncTransport(API_KEY)
    try:
        response = transport.get(origin.url + "/session/s_1/recording", None, True)
    finally:
        transport.close()

    assert response.data == [{"type": 0, "data": {}}]
    assert origin.requests[0]["api_key"] == API_KEY
    assert len(target.requests) == 1
    assert target.requests[0]["api_key"] is None
    assert target.requests[0]["authorization"] is None
    assert target.requests[0]["method"] == "GET"


def test_sync_same_origin_redirect_keeps_api_key(make_server):
    origin = make_server(
        lambda method, path: ("redirect", 302, "/team/credit-info-final")
        if path == "/team/credit-info"
        else ("json", 200, {"credits": 42})
        if path == "/team/credit-info-final"
        else not_found(method, path)
    )
    transport = SyncTransport(API_KEY)
    try:
        response = transport.get(origin.url + "/team/credit-info", None, True)
    finally:
        transport.close()

    assert response.data == {"credits": 42}
    assert [request["path"] for request in origin.requests] == [
        "/team/credit-info",
        "/team/credit-info-final",
    ]
    assert all(request["api_key"] == API_KEY for request in origin.requests)


def test_sync_redirect_loop_is_bounded(make_server):
    origin = make_server(
        lambda method, path: ("redirect", 302, "/team/credit-info?sig=LEAKME")
    )
    transport = SyncTransport(API_KEY)
    try:
        with pytest.raises(HyperbrowserError) as excinfo:
            transport.get(origin.url + "/team/credit-info?param=1", None, True)
    finally:
        transport.close()

    assert "Too many redirects" in str(excinfo.value)
    assert excinfo.value.retryable is False
    # Redirect URLs carry presigned signatures in queries; the error message
    # must never include them.
    assert "LEAKME" not in str(excinfo.value)
    assert "param=1" not in str(excinfo.value)
    # The first request plus MAX_REDIRECTS follows, then the loop gives up.
    assert len(origin.requests) == MAX_REDIRECTS + 1


def test_sync_api_key_is_never_reattached_after_leaving_the_origin(make_server):
    def origin_handle(method, path):
        if path == "/start":
            return ("redirect", 302, target.url + "/hop")
        return ("json", 200, {"back": True})

    def target_handle(method, path):
        return ("redirect", 302, origin.url + "/returned")

    target = make_server(target_handle)
    origin = make_server(origin_handle)
    transport = SyncTransport(API_KEY)
    try:
        response = transport.get(origin.url + "/start", None, True)
    finally:
        transport.close()

    assert response.data == {"back": True}
    assert origin.requests[0]["api_key"] == API_KEY
    # The hop back to the original origin is a continuation of a chain that
    # already left it, so the API key stays off.
    assert origin.requests[1]["api_key"] is None
    assert target.requests[0]["api_key"] is None


def test_sync_manager_get_recording_follows_presigned_download(make_server):
    from hyperbrowser import Hyperbrowser

    target = make_server(
        lambda method, path: ("json", 200, [{"type": 0, "timestamp": 123, "data": {"url": "https://x"}}])
        if path == "/presigned/recording.json"
        else not_found(method, path)
    )
    origin = make_server(
        lambda method, path: ("redirect", 302, target.url + "/presigned/recording.json")
        if path == "/api/session/s_1/recording"
        else not_found(method, path)
    )
    client = Hyperbrowser(api_key=API_KEY, base_url=origin.url)
    try:
        recordings = client.sessions.get_recording("s_1")
    finally:
        client.close()

    assert len(recordings) == 1
    assert recordings[0].type == 0
    assert origin.requests[0]["api_key"] == API_KEY
    assert target.requests[0]["api_key"] is None


def test_async_cross_origin_redirect_never_forwards_api_key(make_server):
    target = make_server(
        lambda method, path: ("json", 200, [{"type": 0, "data": {}}])
        if path == "/presigned/recording.json"
        else not_found(method, path)
    )
    origin = make_server(
        lambda method, path: ("redirect", 302, target.url + "/presigned/recording.json")
        if path == "/session/s_1/recording"
        else not_found(method, path)
    )

    async def run():
        transport = AsyncTransport(API_KEY)
        try:
            return await transport.get(origin.url + "/session/s_1/recording", None, True)
        finally:
            await transport.close()

    response = asyncio.run(run())

    assert response.data == [{"type": 0, "data": {}}]
    assert origin.requests[0]["api_key"] == API_KEY
    assert len(target.requests) == 1
    assert target.requests[0]["api_key"] is None
    assert target.requests[0]["authorization"] is None


def test_async_same_origin_redirect_keeps_api_key(make_server):
    origin = make_server(
        lambda method, path: ("redirect", 302, "/team/credit-info-final")
        if path == "/team/credit-info"
        else ("json", 200, {"credits": 42})
        if path == "/team/credit-info-final"
        else not_found(method, path)
    )

    async def run():
        transport = AsyncTransport(API_KEY)
        try:
            return await transport.get(origin.url + "/team/credit-info", None, True)
        finally:
            await transport.close()

    response = asyncio.run(run())

    assert response.data == {"credits": 42}
    assert [request["path"] for request in origin.requests] == [
        "/team/credit-info",
        "/team/credit-info-final",
    ]
    assert all(request["api_key"] == API_KEY for request in origin.requests)


def test_async_redirect_loop_is_bounded(make_server):
    origin = make_server(
        lambda method, path: ("redirect", 302, "/team/credit-info?sig=LEAKME")
    )

    async def run():
        transport = AsyncTransport(API_KEY)
        try:
            await transport.get(origin.url + "/team/credit-info?param=1", None, True)
        finally:
            await transport.close()

    with pytest.raises(HyperbrowserError) as excinfo:
        asyncio.run(run())

    assert "Too many redirects" in str(excinfo.value)
    assert excinfo.value.retryable is False
    assert "LEAKME" not in str(excinfo.value)
    assert "param=1" not in str(excinfo.value)
    assert len(origin.requests) == MAX_REDIRECTS + 1


def test_async_manager_get_recording_follows_presigned_download(make_server):
    from hyperbrowser import AsyncHyperbrowser

    target = make_server(
        lambda method, path: ("json", 200, [{"type": 0, "timestamp": 123, "data": {"url": "https://x"}}])
        if path == "/presigned/recording.json"
        else not_found(method, path)
    )
    origin = make_server(
        lambda method, path: ("redirect", 302, target.url + "/presigned/recording.json")
        if path == "/api/session/s_1/recording"
        else not_found(method, path)
    )

    async def run():
        client = AsyncHyperbrowser(api_key=API_KEY, base_url=origin.url)
        try:
            return await client.sessions.get_recording("s_1")
        finally:
            await client.close()

    recordings = asyncio.run(run())

    assert len(recordings) == 1
    assert recordings[0].type == 0
    assert origin.requests[0]["api_key"] == API_KEY
    assert target.requests[0]["api_key"] is None
