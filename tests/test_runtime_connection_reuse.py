"""Count the TCP connections that sandbox runtime requests open."""

import asyncio
import gc
import json
import os
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.client.managers.async_manager.sandboxes import (
    sandbox_transport as async_transport,
)
from hyperbrowser.client.managers.async_manager.sandboxes.sandbox_processes import (
    SandboxProcessesApi as AsyncProcesses,
)
from hyperbrowser.client.managers.sync_manager.sandboxes import (
    sandbox_transport as sync_transport,
)
from hyperbrowser.client.managers.sync_manager.sandboxes.sandbox_processes import (
    SandboxProcessesApi as SyncProcesses,
)
from hyperbrowser.sandbox_common import RuntimeConnection

PROCESS = {"id": "p1", "command": "true", "cwd": "/tmp", "started_at": 1}


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.server.connections += 1

        def finish(self):
            super().finish()
            self.server.closed.set()

        def chunk(self, data):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
            self.wfile.flush()

        def do_GET(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.server.cookies.append(self.headers.get("Cookie"))
            if self.headers.get("Accept") == "text/event-stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                started = dict(PROCESS, status="running")
                done = dict(PROCESS, status="exited", exit_code=0, last_seq=0)
                self.chunk(
                    b"event: started\ndata: %s\n\n" % json.dumps(started).encode()
                )
                if self.path.endswith("/endless"):
                    self.server.stopped.wait(10)
                    return
                self.chunk(b"event: done\ndata: %s\n\n" % json.dumps(done).encode())
                if self.server.ending == "silent":
                    self.server.stopped.wait(10)
                    return
                if self.server.ending == "pinging":
                    # Each ping resets the client's idle timeout.
                    while not self.server.stopped.wait(0.1):
                        self.chunk(b": ping\n\n")
                    return
                if self.server.ending == "dropped":
                    self.close_connection = True
                    return
                time.sleep(self.server.end_delay)
                self.chunk(b"")
                return
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Set-Cookie", "sandbox=one")
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.connections, server.cookies = 0, []
    server.end_delay, server.ending = 0, None
    server.stopped, server.closed = threading.Event(), threading.Event()
    threading.Thread(
        target=partial(server.serve_forever, poll_interval=0.02), daemon=True
    ).start()
    yield server
    server.stopped.set()
    server.shutdown()
    server.server_close()


def _connection(server) -> RuntimeConnection:
    return RuntimeConnection(
        sandbox_id="sbx",
        base_url="http://127.0.0.1:{}".format(server.server_port),
        token="token",
    )


def _sync(server, http=None):
    return sync_transport.RuntimeTransport(lambda _: _connection(server), http=http)


def _async(server, http=None):
    async def resolve(_):
        return _connection(server)

    return async_transport.RuntimeTransport(resolve, http=http)


def test_sync_handles_of_one_client_share_connections(server):
    client = Hyperbrowser(api_key="key")
    for _ in range(5):
        handle = _sync(server, client.runtime_http)
        assert handle.request_json("/a") == {"ok": True}
        assert b"".join(handle.stream_bytes("/b")) == b'{"ok": true}'
        assert len(list(handle.stream_sse("/c"))) == 2
    assert server.connections == 1
    # Another sandbox's cookie must never be sent.
    assert set(server.cookies) == {None}

    # A sandbox handle still works after its client is closed, as before.
    client.close()
    assert handle.request_json("/a") == {"ok": True}
    assert server.connections == 2
    client.close()


@pytest.mark.anyio
async def test_async_handles_of_one_client_share_connections(server):
    async with AsyncHyperbrowser(api_key="key") as client:
        for _ in range(5):
            handle = _async(server, client.runtime_http)
            assert await handle.request_json("/a") == {"ok": True}
            assert [c async for c in handle.stream_bytes("/b")] == [b'{"ok": true}']
            assert len([e async for e in handle.stream_sse("/c")]) == 2
        assert server.connections == 1
        assert set(server.cookies) == {None}
    assert await handle.request_json("/a") == {"ok": True}
    assert server.connections == 2
    await client.close()


def test_sync_commands_reuse_a_connection(server):
    processes = SyncProcesses(_sync(server))
    for _ in range(5):
        assert processes.start("true").wait().exit_code == 0
    assert server.connections <= 2


@pytest.mark.anyio
async def test_async_commands_reuse_a_connection(server):
    processes = AsyncProcesses(_async(server))
    for _ in range(5):
        assert (await (await processes.start("true")).wait()).exit_code == 0
    assert server.connections <= 2


def test_async_transport_works_in_several_event_loops(server):
    handle = _async(server)
    for _ in range(3):
        assert asyncio.run(handle.request_json("/a")) == {"ok": True}
    # Clients of closed loops are dropped.
    assert len(handle._http._clients) == 1


def test_disconnect_leaves_a_released_connection_alone(server):
    handle = _sync(server)
    disconnects = []
    assert len(list(handle.stream_sse("/a", on_open=disconnects.append))) == 2
    # The connection is back in the pool and may serve another request by now.
    disconnects[0]()
    assert handle.request_json("/b") == {"ok": True}
    assert server.connections == 1


def test_disconnect_interrupts_a_running_stream(server):
    handle = _sync(server)
    disconnects = []
    events = handle.stream_sse("/endless", on_open=disconnects.append)
    assert next(events)["event"] == "started"
    threading.Timer(0.1, disconnects[0]).start()
    with pytest.raises(Exception):
        next(events)
    # The interrupted connection is not used again.
    assert handle.request_json("/b") == {"ok": True}
    assert server.connections == 2


def test_forked_child_opens_its_own_connection(server, monkeypatch):
    # No lock is involved: a child could inherit it from a thread that is gone.
    http = _sync(server)._http
    parent = http.client
    assert http.client is parent
    monkeypatch.setattr(os, "getpid", lambda: -1)
    assert http.client is not parent


def test_sync_exec_reuses_its_connection(server):
    server.end_delay = 0.05
    processes = SyncProcesses(_sync(server))
    for _ in range(5):
        assert processes.exec("true").exit_code == 0
    assert server.connections == 1


@pytest.mark.anyio
async def test_async_exec_reuses_its_connection(server):
    server.end_delay = 0.05
    processes = AsyncProcesses(_async(server))
    for _ in range(5):
        assert (await processes.exec("true")).exit_code == 0
    assert server.connections == 1


@pytest.mark.parametrize("ending", ["silent", "dropped", "pinging"])
def test_sync_result_survives_a_bad_stream_end(server, ending):
    server.ending = ending
    started = time.monotonic()
    assert SyncProcesses(_sync(server)).exec("true").exit_code == 0
    assert time.monotonic() - started < 3


def test_sync_wait_does_not_leave_a_stream_open(server):
    server.ending = "pinging"
    process = SyncProcesses(_sync(server)).start("true")
    assert process.wait().exit_code == 0
    process._collector.join(3)
    assert not process._collector.is_alive()


@pytest.mark.anyio
@pytest.mark.parametrize("ending", ["silent", "dropped", "pinging"])
async def test_async_result_survives_a_bad_stream_end(server, ending):
    server.ending = ending
    started = time.monotonic()
    assert (await AsyncProcesses(_async(server)).exec("true")).exit_code == 0
    assert time.monotonic() - started < 3


@pytest.mark.anyio
async def test_async_wait_timeout_ignores_the_stream_end(server):
    server.end_delay = 0.5
    process = await AsyncProcesses(_async(server)).start("true")
    assert (await process.wait(timeout_ms=200)).exit_code == 0


def test_async_close_drops_connections_of_closed_loops(server):
    client = AsyncHyperbrowser(api_key="key")
    handle = _async(server, client.runtime_http)
    asyncio.run(handle.request_json("/a"))
    asyncio.run(client.close())
    gc.collect()
    assert server.closed.wait(2)
