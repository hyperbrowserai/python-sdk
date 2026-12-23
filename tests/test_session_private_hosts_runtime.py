import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import ValidationError

from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import (
    CreateSessionParams,
    SessionDetail,
    SessionLaunchState,
    SessionRuntimeDetail,
)


def _future_iso(hours: int = 1) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def _browser_runtime_payload(
    session_id: str = "sess_vm_123",
    *,
    status: str = "active",
    token: str = "rt_token_1",
    token_expires_at: str = None,
    include_runtime: bool = True,
):
    payload = {
        "id": session_id,
        "status": status,
        "region": "us-central",
        "sessionUrl": f"https://app.hyperbrowser.ai/sessions/{session_id}",
        "token": token,
        "tokenExpiresAt": token_expires_at or _future_iso(1),
    }
    if include_runtime:
        payload["runtime"] = {
            "transport": "regional_proxy",
            "host": "https://us-central.runtime.hyperbrowser.ai",
            "baseUrl": f"https://us-central.runtime.hyperbrowser.ai/sandbox/{session_id}",
        }
    return payload


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def sdk(request):
    """Exercise the same wire contract through both public clients and transports."""
    is_async = request.param
    loop = asyncio.new_event_loop()
    client = (AsyncHyperbrowser if is_async else Hyperbrowser)(api_key="test-key")
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(400, json={"message": "fixture stops before parsing"})

    def call(method, *args, **kwargs):
        result = method(*args, **kwargs)
        return loop.run_until_complete(result) if is_async else result

    call(client.transport.close)
    client.transport.client = (httpx.AsyncClient if is_async else httpx.Client)(
        transport=httpx.MockTransport(handler),
        headers={"x-api-key": "test-key"},
        timeout=30,
    )
    if is_async:
        client.transport._closed = False
    yield client, call, calls
    call(client.close)
    loop.close()


def _sent_bodies(sdk, method, params_list):
    _, call, calls = sdk
    for params in params_list:
        with pytest.raises(HyperbrowserError):
            call(method, params)
    return [json.loads(req.content) for req in calls]


def test_private_hosts_on_the_wire(sdk):
    client = sdk[0]
    hosts = ["10.0.0.0/8", "100.64.0.0/10", "internal.corp.local"]
    bodies = _sent_bodies(
        sdk,
        client.sessions.create,
        [
            {},
            {"private_hosts": hosts},
            CreateSessionParams(private_hosts=hosts),
            {"private_hosts": []},
        ],
    )
    assert "privateHosts" not in bodies[0]
    assert bodies[1]["privateHosts"] == hosts
    assert bodies[2]["privateHosts"] == hosts
    assert bodies[3]["privateHosts"] == []


def test_private_hosts_passed_through_agent_session_options(sdk):
    client = sdk[0]
    hosts = ["10.10.0.0/16", "db.internal"]
    bodies = _sent_bodies(
        sdk,
        client.agents.browser_use.start,
        [
            {
                "task": "Open internal dashboard",
                "session_options": {"private_hosts": hosts},
            }
        ],
    )
    assert bodies[0]["sessionOptions"]["privateHosts"] == hosts


def test_private_hosts_invalid_type_fails_before_sending(sdk):
    client, call, calls = sdk
    with pytest.raises(ValidationError):
        call(client.sessions.create, {"private_hosts": "10.0.0.1"})
    assert calls == []


def test_session_launch_state_and_detail_parse_private_hosts_and_runtime_token():
    launch_state = SessionLaunchState(
        **{
            "allowInternetAccess": True,
            "privateHosts": ["10.0.0.0/8", "service.internal"],
        }
    )
    assert launch_state.private_hosts == ["10.0.0.0/8", "service.internal"]

    detail = SessionDetail(
        **{
            "id": "sess_vm_123",
            "teamId": "team_1",
            "status": "active",
            "createdAt": "2026-12-24T00:00:00Z",
            "updatedAt": "2026-12-24T00:00:00Z",
            "sessionUrl": "https://app.hyperbrowser.ai/sessions/sess_vm_123",
            "proxyDataConsumed": "0",
            "liveUrl": "https://live.hyperbrowser.ai/sess_vm_123",
            "token": "session_jwt",
            "sandboxRuntimeToken": "runtime_jwt",
            "launchState": {"privateHosts": ["100.64.0.0/10"]},
        }
    )
    assert detail.sandbox_runtime_token == "runtime_jwt"
    assert detail.launch_state is not None
    assert detail.launch_state.private_hosts == ["100.64.0.0/10"]


def test_session_runtime_detail_does_not_require_full_sandbox_fields():
    detail = SessionRuntimeDetail(**_browser_runtime_payload("sess_minimal"))
    assert detail.id == "sess_minimal"
    assert detail.status == "active"
    assert detail.region == "us-central"
    assert detail.token == "rt_token_1"
    assert detail.runtime is not None
    assert (
        detail.runtime.base_url
        == "https://us-central.runtime.hyperbrowser.ai/sandbox/sess_minimal"
    )


def _make_runtime_test_fixture(is_async, monkeypatch, control_handler, runtime_handler):
    client = (AsyncHyperbrowser if is_async else Hyperbrowser)(api_key="test-key")
    original_client_cls = httpx.AsyncClient if is_async else httpx.Client

    control_transport = httpx.MockTransport(control_handler)
    runtime_transport = httpx.MockTransport(runtime_handler)

    client.transport.client = original_client_cls(
        transport=control_transport,
        headers={"x-api-key": "test-key"},
        timeout=30,
    )
    if is_async:
        client.transport._closed = False

    def patched_client(*args, **kwargs):
        kwargs["transport"] = runtime_transport
        return original_client_cls(*args, **kwargs)

    monkeypatch.setattr(
        httpx,
        "AsyncClient" if is_async else "Client",
        patched_client,
    )
    return client


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
def test_connect_runtime_exec_run_as_root_and_files(is_async, monkeypatch):
    loop = asyncio.new_event_loop()

    def run(fn, *args, **kwargs):
        res = fn(*args, **kwargs)
        return loop.run_until_complete(res) if is_async else res

    control_requests = []
    runtime_requests = []

    def control_handler(req: httpx.Request) -> httpx.Response:
        control_requests.append(req)
        assert req.method == "GET"
        assert req.url.path == "/api/sandbox/sess_vm_123"
        return httpx.Response(200, json=_browser_runtime_payload("sess_vm_123"))

    def runtime_handler(req: httpx.Request) -> httpx.Response:
        runtime_requests.append(req)
        assert req.headers["authorization"] == "Bearer rt_token_1"
        if req.method == "POST" and req.url.path == "/sandbox/sess_vm_123/processes":
            body = json.loads(req.content)
            assert body["command"] == "tailscaled --tun=userspace-networking"
            assert body["runAs"] == "root"
            sse_body = (
                'event: started\ndata: {"id":"proc_1","status":"running","command":"tailscaled --tun=userspace-networking","cwd":"/","pid":42,"startedAt":1700000000000}\n\n'
                'event: output\ndata: {"seq":1,"stream":"stdout","data":"tailscaled ready\\n","timestamp":1700000000100}\n\n'
                'event: done\ndata: {"id":"proc_1","status":"exited","exitCode":0,"startedAt":1700000000000,"completedAt":1700000000200,"last_seq":1}\n\n'
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=sse_body.encode("utf-8"),
            )
        if req.method == "POST" and req.url.path == "/sandbox/sess_vm_123/files/write":
            body = json.loads(req.content)
            assert body["path"] == "/etc/wireguard/wg0.conf"
            assert body["data"] == "[Interface]\n"
            assert body["encoding"] == "utf8"
            return httpx.Response(
                200,
                json={
                    "files": [
                        {
                            "path": "/etc/wireguard/wg0.conf",
                            "name": "wg0.conf",
                            "type": "file",
                        }
                    ]
                },
            )
        raise AssertionError(f"Unexpected runtime request: {req.method} {req.url}")

    client = _make_runtime_test_fixture(
        is_async, monkeypatch, control_handler, runtime_handler
    )
    try:
        runtime = run(client.sessions.connect_runtime, "sess_vm_123")
        assert runtime.id == "sess_vm_123"
        assert runtime.status == "active"
        assert runtime.region == "us-central"
        assert runtime.runtime is not None

        result = run(
            runtime.exec,
            "tailscaled --tun=userspace-networking",
            run_as="root",
        )
        assert result.exit_code == 0
        assert result.stdout == "tailscaled ready\n"

        written = run(runtime.files.write, "/etc/wireguard/wg0.conf", "[Interface]\n")
        assert written.path == "/etc/wireguard/wg0.conf"
        assert len(control_requests) == 1
        assert len(runtime_requests) == 2
    finally:
        run(client.close)
        loop.close()


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
def test_connect_runtime_refreshes_token_on_401(is_async, monkeypatch):
    loop = asyncio.new_event_loop()

    def run(fn, *args, **kwargs):
        res = fn(*args, **kwargs)
        return loop.run_until_complete(res) if is_async else res

    token_counter = {"count": 0}
    seen_tokens = []

    def control_handler(req: httpx.Request) -> httpx.Response:
        token_counter["count"] += 1
        return httpx.Response(
            200,
            json=_browser_runtime_payload(
                "sess_vm_refresh", token=f"rt_token_{token_counter['count']}"
            ),
        )

    def runtime_handler(req: httpx.Request) -> httpx.Response:
        auth = req.headers["authorization"]
        seen_tokens.append(auth)
        if auth == "Bearer rt_token_1":
            return httpx.Response(401, json={"message": "expired"})
        return httpx.Response(200, json={"data": []})

    client = _make_runtime_test_fixture(
        is_async, monkeypatch, control_handler, runtime_handler
    )
    try:
        runtime = run(client.sessions.connect_runtime, "sess_vm_refresh")
        listed = run(runtime.processes.list)
        assert listed.data == []
        assert token_counter["count"] == 2
        assert seen_tokens == ["Bearer rt_token_1", "Bearer rt_token_2"]
    finally:
        run(client.close)
        loop.close()


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
def test_connect_runtime_rejects_unavailable_session(is_async, monkeypatch):
    loop = asyncio.new_event_loop()

    def run(fn, *args, **kwargs):
        res = fn(*args, **kwargs)
        return loop.run_until_complete(res) if is_async else res

    def control_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/sess_closed"):
            return httpx.Response(
                200,
                json=_browser_runtime_payload("sess_closed", status="closed"),
            )
        return httpx.Response(
            403,
            json={
                "message": "Sandbox runtime is not available for this browser session."
            },
        )

    def runtime_handler(req: httpx.Request) -> httpx.Response:
        raise AssertionError("Runtime should not be called")

    client = _make_runtime_test_fixture(
        is_async, monkeypatch, control_handler, runtime_handler
    )
    try:
        with pytest.raises(HyperbrowserError) as closed_err:
            run(client.sessions.connect_runtime, "sess_closed")
        assert closed_err.value.code == "session_runtime_not_running"
        assert closed_err.value.status_code == 409

        with pytest.raises(HyperbrowserError) as forbidden_err:
            run(client.sessions.connect_runtime, "sess_forbidden")
        assert forbidden_err.value.status_code == 403
    finally:
        run(client.close)
        loop.close()


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
def test_connect_runtime_supports_secret_process_start(is_async, monkeypatch):
    loop = asyncio.new_event_loop()

    def run(fn, *args, **kwargs):
        res = fn(*args, **kwargs)
        return loop.run_until_complete(res) if is_async else res

    control_requests = []

    def control_handler(req: httpx.Request) -> httpx.Response:
        control_requests.append(req)
        if req.method == "GET" and req.url.path == "/api/sandbox/sess_vm_sec":
            return httpx.Response(200, json=_browser_runtime_payload("sess_vm_sec"))
        if (
            req.method == "POST"
            and req.url.path == "/api/sandbox/sess_vm_sec/processes"
        ):
            body = json.loads(req.content)
            assert body["command"] == "tailscale up --auth-key=$TS_AUTHKEY"
            assert body["runAs"] == "root"
            assert body["secrets"] == {"TS_AUTHKEY": {"name": "ts_authkey"}}
            return httpx.Response(
                200,
                json={
                    "process": {
                        "id": "proc_sec_1",
                        "status": "running",
                        "command": body["command"],
                        "cwd": "/",
                        "pid": 99,
                        "startedAt": 1700000000000,
                    },
                    "secrets": [
                        {
                            "env": "TS_AUTHKEY",
                            "secretId": "sec_1",
                            "name": "ts_authkey",
                            "version": 1,
                        }
                    ],
                },
            )
        raise AssertionError(f"Unexpected control request: {req.method} {req.url}")

    def runtime_handler(req: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected runtime request: {req.method} {req.url}")

    client = _make_runtime_test_fixture(
        is_async, monkeypatch, control_handler, runtime_handler
    )
    try:
        runtime = run(client.sessions.connect_runtime, "sess_vm_sec")
        handle = run(
            runtime.processes.start,
            "tailscale up --auth-key=$TS_AUTHKEY",
            run_as="root",
            secrets={"TS_AUTHKEY": {"name": "ts_authkey"}},
        )
        assert handle.id == "proc_sec_1"
        assert handle.secrets is not None
        assert len(handle.secrets) == 1
        assert handle.secrets[0].env == "TS_AUTHKEY"
        assert len(control_requests) == 2
    finally:
        run(client.close)
        loop.close()
