import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import PlaywrightExecuteParams, ReplExecuteParams
from hyperbrowser.tools import PlaywrightExecuteTool

EXECUTED = {
    "success": True,
    "result": {"snake_key": 1, "camelKey": None},
    "stdout": "",
    "stderr": "",
    "error": None,
    "tab": {"targetId": "t", "url": "https://a.test/", "created": True},
    "executor": "a",
    "durationMs": 7,
    "truncated": False,
}
EVALUATED = {
    "success": False,
    "replId": "r1",
    "content": [
        {"type": "text", "channel": "write", "text": "hi"},
        {"type": "image", "mimeType": "image/png", "data": "AAAA"},
    ],
    "contentTruncated": False,
    "durationMs": 7,
    "error": {"name": "Error", "message": "no"},
    "tab": {"targetId": "t", "url": "https://a.test/", "created": False},
    "replTerminated": True,
}


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def sdk(request):
    """Exercise the same wire contract through both public clients."""
    is_async = request.param
    loop = asyncio.new_event_loop()
    client = (AsyncHyperbrowser if is_async else Hyperbrowser)(api_key="test-key")
    calls = []
    outcomes = []

    def handler(req):
        calls.append(req)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def call(method, *args):
        result = method(*args)
        return loop.run_until_complete(result) if is_async else result

    call(client.transport.close)
    client.transport.client = (httpx.AsyncClient if is_async else httpx.Client)(
        transport=httpx.MockTransport(handler),
        headers={"x-api-key": "test-key"},
        timeout=30,
    )
    if is_async:
        client.transport._closed = False
    client.is_async = is_async
    yield client, call, calls, outcomes
    call(client.close)
    loop.close()


def respond(outcomes, payload, status=200):
    outcomes.append(httpx.Response(status, json=payload))


def test_playwright_execute(sdk):
    client, call, calls, outcomes = sdk
    for params in [
        {"code": "return 1", "executor": "a", "timeout_seconds": 120},
        PlaywrightExecuteParams(code="return 1", executor="a", timeout_seconds=120),
    ]:
        respond(outcomes, EXECUTED)
        result = call(client.sessions.playwright.execute, "s/1", params)
        assert result.result == {"snake_key": 1, "camelKey": None}
        assert (result.tab.url, result.duration_ms) == ("https://a.test/", 7)
        request = calls[-1]
        assert request.method == "POST"
        assert request.url.raw_path.decode() == "/api/session/s%2F1/playwright/execute"
        assert json.loads(request.content) == {
            "code": "return 1",
            "executor": "a",
            "timeoutSeconds": 120,
        }
        assert request.extensions["timeout"]["read"] == 155


def test_repl(sdk):
    client, call, calls, outcomes = sdk
    respond(outcomes, EVALUATED)
    result = call(
        client.sessions.repl.execute,
        "s",
        {"code": "1", "reset": True, "target_id": "t"},
    )
    # Code that raises does not raise here.
    assert (result.success, result.error.message) == (False, "no")
    assert (result.repl_id, result.repl_terminated) == ("r1", True)
    assert result.tab.target_id == "t"
    assert [item.type for item in result.content] == ["text", "image"]
    assert calls[-1].url.path == "/api/session/s/repl"
    assert json.loads(calls[-1].content) == {
        "code": "1",
        "reset": True,
        "targetId": "t",
        "timeoutSeconds": 60,
    }
    respond(outcomes, EVALUATED)
    call(client.sessions.repl.reset, "s")
    assert json.loads(calls[-1].content) == {"reset": True}


def test_code_is_never_sent_twice(sdk):
    client, call, calls, outcomes = sdk
    respond(
        outcomes,
        {"message": "lost", "code": "outcome_unknown", "retryable": False},
        502,
    )
    with pytest.raises(HyperbrowserError) as failure:
        call(client.sessions.playwright.execute, "s", {"code": "1"})
    assert (failure.value.code, failure.value.retryable) == ("outcome_unknown", False)
    assert len(calls) == 1


def test_an_outcome_that_was_lost_is_unknown(sdk):
    client, call, calls, outcomes = sdk
    sessions = client.sessions
    for outcome in [
        httpx.Response(503, json={"message": "busy"}),
        httpx.Response(504, text="<html>"),
        httpx.ReadError("reset"),
        httpx.ReadTimeout("slow"),
        # The code ran, but the answer cannot be read.
        httpx.Response(200),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"status": "ok"}),
    ]:
        for method, args in [
            (sessions.playwright.execute, ("s", {"code": "1"})),
            (sessions.repl.execute, ("s", {"code": "1"})),
            (sessions.repl.reset, ("s",)),
        ]:
            outcomes.append(outcome)
            with pytest.raises(HyperbrowserError) as failure:
                call(method, *args)
            assert failure.value.code == "outcome_unknown"
            assert failure.value.retryable is False
    assert len(calls) == 21


def test_a_request_that_did_not_run_keeps_its_error(sdk):
    client, call, calls, outcomes = sdk
    for outcome, code in [
        (httpx.ConnectError("refused"), None),
        (UnicodeEncodeError("utf-8", "\ud800", 0, 1, "surrogate"), None),
        (httpx.Response(404, json={"message": "Session not found"}), None),
        (
            httpx.Response(429, json={"message": "Busy", "code": "too_many_calls"}),
            "too_many_calls",
        ),
        (
            httpx.Response(503, json={"message": "x", "code": "code_runtime_failed"}),
            "code_runtime_failed",
        ),
    ]:
        outcomes.append(outcome)
        with pytest.raises(HyperbrowserError) as failure:
            call(client.sessions.playwright.execute, "s", {"code": "1"})
        assert failure.value.code == code


def test_executors(sdk):
    client, call, calls, outcomes = sdk
    respond(
        outcomes,
        {
            "executors": [
                {
                    "name": "default",
                    "state": "idle",
                    "createdAt": "2026-12-25T00:00:00Z",
                }
            ],
            "playwrightVersion": "1.63.0",
        },
    )
    listed = call(client.sessions.playwright.list_executors, "s")
    assert listed.executors[0].created_at.year == 2026
    outcomes.append(httpx.Response(204))
    assert call(client.sessions.playwright.delete_executor, "s", "a/b") is None
    assert calls[-1].method == "DELETE"
    assert calls[-1].url.raw_path.endswith(b"/playwright/executors/a%2Fb")


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"code": ""},
        {"code": "1", "timeout_seconds": 0},
        {"code": "1", "timeout_seconds": 121},
        {"code": "1", "other": True},
    ],
)
def test_wrong_requests_are_refused(params):
    for model in (PlaywrightExecuteParams, ReplExecuteParams):
        with pytest.raises(ValidationError):
            model(**params)
    with pytest.raises(ValidationError):
        PlaywrightExecuteParams(code="1", executor="a b")


def test_tool(sdk):
    client, call, calls, outcomes = sdk
    runnable = (
        PlaywrightExecuteTool.async_runnable
        if client.is_async
        else PlaywrightExecuteTool.runnable
    )

    def run(params):
        return json.loads(call(runnable, client, "s", params))

    respond(outcomes, EXECUTED)
    result = run({"code": "1", "timeout_seconds": None})
    # The value the code returned reaches the model as it was.
    assert result["result"] == {"snake_key": 1, "camelKey": None}
    assert json.loads(calls[-1].content) == {"code": "1", "timeoutSeconds": 60}
    respond(outcomes, {**EXECUTED, "result": None})
    assert run({"code": "1", "target_id": "t"})["result"] is None
    assert json.loads(calls[-1].content)["targetId"] == "t"
    respond(outcomes, EXECUTED)
    run({"code": "1", "target_id": None, "targetId": "t"})
    assert json.loads(calls[-1].content)["targetId"] == "t"
    outcomes.append(httpx.Response(200))
    assert run({"code": "1"})["error"]["code"] == "outcome_unknown"
    sent = len(calls)
    for params in [
        {},
        {"code": 1},
        {"code": "1", "timeout_seconds": 500},
        "1",
    ]:
        assert run(params)["error"]["code"] == "invalid_request"
    assert len(calls) == sent
    # The application picks the executor, not the model.
    respond(outcomes, EXECUTED)
    run({"code": "1", "executor": "other"})
    assert "executor" not in json.loads(calls[-1].content)
    assert (
        PlaywrightExecuteTool.openai_tool_definition["function"]["parameters"]
        is PlaywrightExecuteTool.anthropic_tool_definition["input_schema"]
    )
