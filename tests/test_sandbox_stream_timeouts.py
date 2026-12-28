"""Exercise stream deadlines with real sockets, including HTTPX body reads."""

import base64
import json
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import anyio
import httpx
import pytest

from hyperbrowser.client.managers.async_manager.sandboxes import (
    sandbox_transport as async_transport,
)
from hyperbrowser.client.managers.async_manager.sandboxes.sandbox_processes import (
    SandboxProcessesApi as AsyncProcesses,
)
from hyperbrowser.client.managers.sandboxes import process_output
from hyperbrowser.client.managers.sync_manager.sandboxes import (
    sandbox_transport as sync_transport,
)
from hyperbrowser.client.managers.sync_manager.sandboxes.sandbox_processes import (
    SandboxProcessesApi as SyncProcesses,
)
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.sandbox_common import RuntimeConnection


@pytest.fixture
def stream_server():
    servers = []

    def start(respond):
        stopped = threading.Event()
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                requests.append((self.command, self.headers.get("Authorization")))
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                try:
                    respond(self, stopped)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Expected when a timeout closes the client socket.

            do_POST = do_GET

            def headers_for(self, status=200, content_type="text/event-stream"):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.end_headers()

            def event(self, name, data):
                self.wfile.write(
                    ("event: " + name + "\ndata: " + json.dumps(data) + "\n\n").encode()
                )
                self.wfile.flush()

            def started(self):
                self.headers_for()
                self.event(
                    "started",
                    {
                        "id": "p1",
                        "status": "running",
                        "command": "quiet",
                        "cwd": "/tmp",
                        "started_at": 1,
                    },
                )

            def finished(self):
                self.event(
                    "output",
                    {
                        "seq": 1,
                        "stream": "stdout",
                        "data": "finished",
                        "timestamp": 2,
                    },
                )
                self.event(
                    "done",
                    {
                        "id": "p1",
                        "status": "exited",
                        "exit_code": 0,
                        "started_at": 1,
                        "completed_at": 2,
                        "last_seq": 1,
                    },
                )

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(
            target=partial(server.serve_forever, poll_interval=0.02), daemon=True
        )
        thread.start()
        servers.append((server, thread, stopped))
        return SimpleNamespace(
            url="http://127.0.0.1:{}".format(server.server_port),
            requests=requests,
        )

    yield start
    for server, thread, stopped in servers:
        stopped.set()
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture(params=["sync", "async"])
def client(request, monkeypatch):
    asynchronous = request.param == "async"
    module = async_transport if asynchronous else sync_transport

    async def call(function, *args, **kwargs):
        if asynchronous:
            return await function(*args, **kwargs)
        return await anyio.to_thread.run_sync(partial(function, *args, **kwargs))

    def create(server, request_timeout, idle_timeout):
        monkeypatch.setattr(module, "PROCESS_STREAM_IDLE_TIMEOUT_SECONDS", idle_timeout)
        refreshes = []

        def resolve(refresh):
            refreshes.append(refresh)
            return RuntimeConnection(
                sandbox_id="test",
                base_url=server.url,
                token="fresh" if refresh else "old",
            )

        async def async_resolve(refresh):
            return resolve(refresh)

        transport = module.RuntimeTransport(
            async_resolve if asynchronous else resolve, timeout=request_timeout
        )
        api = (AsyncProcesses if asynchronous else SyncProcesses)(transport)
        return SimpleNamespace(
            api=api, transport=transport, call=call, refreshes=refreshes
        )

    return create


@pytest.mark.anyio
async def test_process_stream_accepts_line_terminators(
    stream_server, client, monkeypatch
):
    # HTTPX 0.23, our minimum supported version, keeps the newline on each line.
    iter_lines = httpx.Response.iter_lines
    aiter_lines = httpx.Response.aiter_lines

    def legacy_lines(response):
        for line in iter_lines(response):
            yield line + "\n"

    async def async_legacy_lines(response):
        async for line in aiter_lines(response):
            yield line + "\n"

    monkeypatch.setattr(httpx.Response, "iter_lines", legacy_lines)
    monkeypatch.setattr(httpx.Response, "aiter_lines", async_legacy_lines)

    def respond(handler, stopped):
        handler.started()
        handler.finished()

    c = client(stream_server(respond), request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    try:
        result = await c.call(handle.wait, timeout_sec=3)
        assert (result.stdout, result.exit_code) == ("finished", 0)
    finally:
        await c.call(handle.disconnect)


@pytest.mark.anyio
@pytest.mark.parametrize("refresh", [False, True])
async def test_quiet_process_and_heartbeats_outlive_request_timeout(
    stream_server, client, refresh
):
    def respond(handler, stopped):
        if refresh and handler.headers["Authorization"] == "Bearer old":
            handler.headers_for(401, "application/json")
            handler.wfile.write(b'{"error":"expired"}')
            return
        handler.started()
        # Longer than the ordinary request timeout, shorter than stream idle.
        if stopped.wait(0.6):
            return
        # Total duration exceeds stream idle too: each heartbeat resets it.
        for _ in range(4):
            handler.event("keepalive", {})
            if stopped.wait(0.25):
                return
        handler.finished()

    server = stream_server(respond)
    c = client(server, request_timeout=0.25, idle_timeout=1.0)
    handle = await c.call(c.api.start, "quiet")
    try:
        result = await c.call(handle.wait, timeout_sec=5)
        assert (result.stdout, result.exit_code) == ("finished", 0)
        assert c.refreshes == ([False, True] if refresh else [False])
        assert len(server.requests) == (2 if refresh else 1)
    finally:
        await c.call(handle.disconnect)


@pytest.mark.anyio
async def test_missing_heartbeats_fail_without_reexecuting(
    stream_server, client, monkeypatch
):
    monkeypatch.setattr(process_output, "STREAM_RESUME_WINDOW_SECONDS", 0)

    def respond(handler, stopped):
        handler.started()
        stopped.wait(10)

    server = stream_server(respond)
    c = client(server, request_timeout=5, idle_timeout=0.25)
    handle = await c.call(c.api.start, "quiet")
    try:
        with pytest.raises(HyperbrowserError) as exc:
            await c.call(handle.wait, timeout_sec=2)
        assert exc.value.code == "incomplete_output"
        assert exc.value.details["process_id"] == "p1"
        assert not exc.value.retryable
        assert len(server.requests) == 1
    finally:
        await c.call(handle.disconnect)


@pytest.mark.anyio
async def test_response_headers_keep_ordinary_request_timeout(stream_server, client):
    def respond(handler, stopped):
        stopped.wait(2)

    server = stream_server(respond)
    c = client(server, request_timeout=0.25, idle_timeout=5)
    with pytest.raises(HyperbrowserError) as exc:
        await c.call(c.api.start, "quiet")
    assert isinstance(exc.value.original_error, httpx.ReadTimeout)
    assert len(server.requests) == 1


@pytest.mark.anyio
async def test_json_body_keeps_ordinary_request_timeout(stream_server, client):
    def respond(handler, stopped):
        handler.headers_for(200, "application/json")
        stopped.wait(2)

    server = stream_server(respond)
    c = client(server, request_timeout=0.25, idle_timeout=5)
    with pytest.raises(HyperbrowserError) as exc:
        await c.call(c.transport.request_json, "/sandbox/processes/p1")
    assert isinstance(exc.value.original_error, httpx.ReadTimeout)
    assert len(server.requests) == 1


def chunk(seq, data, encoded=True):
    return {
        "seq": seq,
        "stream": "stdout",
        "timestamp": seq,
        **(
            {"data": base64.b64encode(data).decode(), "encoding": "base64"}
            if encoded
            # What a sandbox without base64 replays sends.
            else {"data": data.decode("utf-8", "replace")}
        ),
    }


def completed(seq):
    return {
        "id": "p1",
        "status": "exited",
        "exit_code": 0,
        "started_at": 1,
        "completed_at": 2,
        "last_seq": seq,
    }


def replay_from(handler):
    query = parse_qs(urlsplit(handler.path).query)
    assert query["encoding"] == ["base64"]
    return int(query["from_seq"][0])


@pytest.fixture
def fast_resume(monkeypatch):
    monkeypatch.setattr(process_output, "STREAM_RESUME_FIRST_DELAY_SECONDS", 0.01)


@pytest.mark.anyio
@pytest.mark.parametrize("ending", ["dropped", "silent", "cut", "cut after line"])
async def test_broken_stream_resumes_where_it_stopped(
    stream_server, client, fast_resume, ending
):
    chunks = [b"a\xe2", b"\x82\xacb", b"c"]  # The second one ends a split euro sign.
    failures = [502, 503]

    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            handler.event("output", chunk(1, chunks[0]))
            if ending == "silent":
                stopped.wait(2)
            elif ending == "cut":  # In the middle of the next event.
                handler.wfile.write(b'event: output\ndata: {"seq": 2, "str')
            elif ending == "cut after line":
                handler.wfile.write(b"event: output\n")
            return  # The connection closes without a completion event.
        if failures:
            handler.headers_for(failures.pop(), "application/json")
            handler.wfile.write(b'{"error":"sandbox handoff timed out"}')
            return
        first = replay_from(handler)
        handler.headers_for()
        handler.event("output", chunk(first, chunks[first - 1]))
        if first == 2:
            return  # Breaks a second time.
        handler.event("done", completed(3))

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=0.25)
    handle = await c.call(c.api.start, "quiet")
    result = await c.call(handle.wait, timeout_sec=5)
    assert (result.stdout, result.exit_code) == ("a€bc", 0)
    assert [method for method, _ in server.requests] == ["POST"] + ["GET"] * 4
    await c.call(handle.disconnect)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status,body,reason",
    [
        (410, {"error": "gone", "code": "replay_window_expired"}, "no longer has"),
        (410, {"error": "sandbox session ended"}, "session ended"),
        (404, {"error": "session not found", "code": "not_found"}, "not found"),
    ],
)
async def test_permanent_errors_end_the_resume(
    stream_server, client, fast_resume, status, body, reason
):
    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            return
        handler.headers_for(status, "application/json")
        handler.wfile.write(json.dumps(body).encode())

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    with pytest.raises(HyperbrowserError, match=reason) as exc:
        await c.call(handle.wait, timeout_sec=5)
    # The same code as before streams were resumed.
    assert exc.value.code == "incomplete_output"
    assert not exc.value.retryable
    assert exc.value.cause.status_code == status
    assert len(server.requests) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("split", [False, True])
async def test_text_replay_never_returns_a_damaged_character(
    stream_server, client, fast_resume, split
):
    text = "€".encode()
    parts = [text[:1], text[1:]] if split else [text, text]

    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            handler.event("output", chunk(1, parts[0]))
            return
        handler.headers_for()
        handler.event("output", chunk(2, parts[1], encoded=False))
        handler.event("done", completed(2))

    c = client(stream_server(respond), request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    if split:
        with pytest.raises(HyperbrowserError, match="resumed exactly"):
            await c.call(handle.wait, timeout_sec=5)
    else:
        assert (await c.call(handle.wait, timeout_sec=5)).stdout == "€€"


@pytest.mark.anyio
@pytest.mark.parametrize("ending", ["disconnect", "close"])
async def test_disconnect_or_client_close_stops_resuming(stream_server, client, ending):
    def respond(handler, stopped):
        handler.started()
        # Closing the sync client only ends a read once something arrives.
        while not stopped.wait(0.1):
            handler.event("keepalive", {})

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=5)
    handle = await c.call(c.api.start, "quiet")
    if ending == "disconnect":
        await c.call(handle.disconnect)
    else:
        await c.call(c.transport._http.close)
    with pytest.raises(HyperbrowserError):
        await c.call(handle.wait, timeout_sec=3)
    await anyio.sleep(0.5)
    assert len(server.requests) == 1


@pytest.mark.anyio
async def test_resume_window_bounds_the_retries(stream_server, client, short_window):
    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
        else:
            handler.headers_for(503, "application/json")
            handler.wfile.write(b'{"error":"sandbox handoff timed out"}')

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    with pytest.raises(HyperbrowserError, match="handoff timed out"):
        await c.call(handle.wait, timeout_sec=5)
    methods = [method for method, _ in server.requests]
    assert methods.count("POST") == 1
    assert methods.count("GET") >= 3


@pytest.fixture
def short_window(monkeypatch, fast_resume):
    monkeypatch.setattr(process_output, "STREAM_RESUME_MAX_DELAY_SECONDS", 0.05)
    monkeypatch.setattr(process_output, "STREAM_RESUME_WINDOW_SECONDS", 0.6)
    monkeypatch.setattr(process_output, "STREAM_HEALTHY_SECONDS", 0.25)


def ping(handler):
    handler.wfile.write(b": ping\n\n")
    handler.wfile.flush()


@pytest.mark.anyio
async def test_quiet_stream_that_worked_gets_a_new_window(
    stream_server, client, short_window
):
    gets = []

    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            return
        gets.append(1)
        handler.headers_for()
        if len(gets) > 4:  # Well after the first window.
            handler.event("done", completed(0))
            return
        # The time counts from the headers, as the first ping can take long.
        stopped.wait(0.4)
        ping(handler)

    c = client(stream_server(respond), request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    assert (await c.call(handle.wait, timeout_sec=5)).exit_code == 0
    assert len(gets) == 5


@pytest.mark.anyio
async def test_output_starts_a_new_window(
    stream_server, client, short_window, monkeypatch
):
    monkeypatch.setattr(process_output, "STREAM_HEALTHY_SECONDS", 60)

    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            return
        first = replay_from(handler)
        handler.headers_for()
        stopped.wait(0.2)
        handler.event("output", chunk(first, b"x"))
        if first == 6:
            handler.event("done", completed(6))

    c = client(stream_server(respond), request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    assert (await c.call(handle.wait, timeout_sec=5)).stdout == "x" * 6


@pytest.mark.anyio
@pytest.mark.parametrize("sent", ["nothing", "ping", "keepalive", "silence"])
async def test_stream_that_never_works_runs_out(
    stream_server, client, short_window, sent
):
    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            return
        handler.headers_for()
        if sent == "ping":
            ping(handler)
        elif sent == "keepalive":
            handler.event("keepalive", {})
        elif sent == "silence":
            stopped.wait(2)  # Being open is not enough.

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=0.3)
    handle = await c.call(c.api.start, "quiet")
    with pytest.raises(HyperbrowserError, match="interrupted") as exc:
        await c.call(handle.wait, timeout_sec=5)
    assert exc.value.code == "incomplete_output"
    assert len(server.requests) >= 3


@pytest.mark.anyio
@pytest.mark.parametrize("ending", ["clean", "broken", "silent"])
async def test_cut_off_start_event_is_a_normal_error(stream_server, client, ending):
    def respond(handler, stopped):
        handler.protocol_version = "HTTP/1.1"
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Transfer-Encoding", "chunked")
        handler.end_headers()
        part = b'event: started\ndata: {"id": "p1"}\n'
        handler.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
        if ending == "clean":
            handler.wfile.write(b"0\r\n\r\n")
        elif ending == "silent":
            stopped.wait(2)
        handler.close_connection = True

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=0.3)
    with pytest.raises(HyperbrowserError, match="may have started") as exc:
        await c.call(c.api.start, "quiet")
    assert exc.value.code == "incomplete_output"
    assert not exc.value.retryable
    assert len(server.requests) == 1


@pytest.mark.anyio
async def test_permanent_error_with_a_broken_body_ends_the_resume(
    stream_server, client, fast_resume
):
    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            return
        handler.send_response(404)
        handler.send_header("Content-Length", "100")
        handler.end_headers()
        handler.wfile.write(b'{"err')

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    with pytest.raises(HyperbrowserError) as exc:
        await c.call(handle.wait, timeout_sec=5)
    assert exc.value.cause.status_code == 404
    assert len(server.requests) == 2


@pytest.mark.anyio
async def test_disconnect_ends_a_resumed_stream(stream_server, client, fast_resume):
    reading, ended = threading.Event(), threading.Event()

    def respond(handler, stopped):
        if handler.command == "POST":
            handler.started()
            return
        handler.headers_for()
        reading.set()
        try:
            while not stopped.wait(0.05):
                ping(handler)
        except OSError:
            ended.set()

    server = stream_server(respond)
    c = client(server, request_timeout=1, idle_timeout=5)
    handle = await c.call(c.api.start, "quiet")
    assert await anyio.to_thread.run_sync(reading.wait, 3)
    await anyio.sleep(0.2)
    await c.call(handle.disconnect)
    assert await anyio.to_thread.run_sync(ended.wait, 3)
    with pytest.raises(HyperbrowserError, match="disconnected"):
        await c.call(handle.wait, timeout_sec=3)
    assert len(server.requests) == 2


@pytest.mark.anyio
async def test_client_closed_while_reopening_ends_the_stream(
    stream_server, client, fast_resume
):
    def respond(handler, stopped):
        handler.started() if handler.command == "POST" else handler.headers_for()
        while handler.command == "GET" and not stopped.wait(0.1):
            ping(handler)

    c = client(stream_server(respond), request_timeout=1, idle_timeout=1)
    resolve, calls = c.transport._resolve_connection, []

    # Close it after the collector has checked that it is open.
    def closing(refresh):
        calls.append(1)
        if len(calls) == 2:
            c.transport._http.close()
        return resolve(refresh)

    async def async_closing(refresh):
        calls.append(1)
        if len(calls) == 2:
            await c.transport._http.close()
        return await resolve(refresh)

    asynchronous = isinstance(c.api, AsyncProcesses)
    c.transport._resolve_connection = async_closing if asynchronous else closing
    handle = await c.call(c.api.start, "quiet")
    with pytest.raises(HyperbrowserError, match="client was closed"):
        await c.call(handle.wait, timeout_sec=3)


@pytest.mark.anyio
async def test_disconnect_interrupts_the_wait_between_attempts(
    stream_server, client, monkeypatch
):
    monkeypatch.setattr(process_output, "STREAM_RESUME_FIRST_DELAY_SECONDS", 30)
    monkeypatch.setattr(process_output, "STREAM_RESUME_MAX_DELAY_SECONDS", 30)
    server = stream_server(lambda handler, stopped: handler.started())
    c = client(server, request_timeout=1, idle_timeout=1)
    handle = await c.call(c.api.start, "quiet")
    await anyio.sleep(0.3)
    with anyio.fail_after(3):
        await c.call(handle.disconnect)
        with pytest.raises(HyperbrowserError, match="disconnected"):
            await c.call(handle.wait)
    assert len(server.requests) == 1
