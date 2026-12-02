import pytest
from pydantic import ValidationError

from hyperbrowser.client.managers.async_manager.web import WebManager as AsyncWebManager
from hyperbrowser.client.managers.sync_manager.web import WebManager
from hyperbrowser.models import (
    FetchActionsOptions,
    FetchClickAction,
    FetchJsAction,
    FetchParams,
    FetchResponse,
    FetchScrollDeltaAction,
    FetchScrollToAction,
    FetchTypeAction,
    FetchWaitDurationAction,
    FetchWaitSelectorAction,
    FetchWaitStateAction,
)


STEPS_INPUT = [
    {
        "type": "click",
        "selector": "#accept",
        "button": "right",
        "double_click": True,
        "timeout_ms": 1000,
    },
    {"type": "click", "selector": "#plain"},
    {
        "type": "type",
        "selector": "input[name=q]",
        "text": "hello",
        "delay_ms": 20,
        "clear": True,
        "timeout_ms": 2000,
    },
    {"type": "type", "selector": "input", "text": ""},
    {"type": "scroll", "delta_y": -300, "delta_x": 40, "timeout_ms": 500},
    {"type": "scroll", "delta_y": 0},
    {"type": "scroll", "to": "end", "timeout_ms": 500},
    {"type": "scroll", "to": "start"},
    {"type": "wait", "until": "duration", "duration_ms": 250},
    {
        "type": "wait",
        "until": "selector",
        "selector": ".ready",
        "state": "hidden",
        "timeout_ms": 3000,
    },
    {"type": "wait", "until": "selector", "selector": ".ready"},
    {
        "type": "wait",
        "until": "state",
        "state": "networkidle",
        "timeout_ms": 4000,
        "idle_time_ms": 600,
    },
    {"type": "wait", "until": "state", "state": "load"},
    {"type": "js", "code": "document.title", "timeout_ms": 100},
    {"type": "js", "code": "1 + 1"},
]

STEPS_WIRE = [
    {
        "type": "click",
        "selector": "#accept",
        "button": "right",
        "doubleClick": True,
        "timeoutMs": 1000,
    },
    {"type": "click", "selector": "#plain"},
    {
        "type": "type",
        "selector": "input[name=q]",
        "text": "hello",
        "delayMs": 20,
        "clear": True,
        "timeoutMs": 2000,
    },
    {"type": "type", "selector": "input", "text": ""},
    {"type": "scroll", "deltaY": -300, "deltaX": 40, "timeoutMs": 500},
    {"type": "scroll", "deltaY": 0},
    {"type": "scroll", "to": "end", "timeoutMs": 500},
    {"type": "scroll", "to": "start"},
    {"type": "wait", "until": "duration", "durationMs": 250},
    {
        "type": "wait",
        "until": "selector",
        "selector": ".ready",
        "state": "hidden",
        "timeoutMs": 3000,
    },
    {"type": "wait", "until": "selector", "selector": ".ready"},
    {
        "type": "wait",
        "until": "state",
        "state": "networkidle",
        "timeoutMs": 4000,
        "idleTimeMs": 600,
    },
    {"type": "wait", "until": "state", "state": "load"},
    {"type": "js", "code": "document.title", "timeoutMs": 100},
    {"type": "js", "code": "1 + 1"},
]

LEGACY_STEPS = [
    FetchClickAction(
        type="click",
        selector="#accept",
        button="right",
        double_click=True,
        timeout_ms=1000,
    ),
    FetchClickAction(type="click", selector="#plain"),
    FetchTypeAction(
        type="type",
        selector="input[name=q]",
        text="hello",
        delay_ms=20,
        clear=True,
        timeout_ms=2000,
    ),
    FetchTypeAction(type="type", selector="input", text=""),
    FetchScrollDeltaAction(type="scroll", delta_y=-300, delta_x=40, timeout_ms=500),
    FetchScrollDeltaAction(type="scroll", delta_y=0),
    FetchScrollToAction(type="scroll", to="end", timeout_ms=500),
    FetchScrollToAction(type="scroll", to="start"),
    FetchWaitDurationAction(type="wait", until="duration", duration_ms=250),
    FetchWaitSelectorAction(
        type="wait",
        until="selector",
        selector=".ready",
        state="hidden",
        timeout_ms=3000,
    ),
    FetchWaitSelectorAction(type="wait", until="selector", selector=".ready"),
    FetchWaitStateAction(
        type="wait",
        until="state",
        state="networkidle",
        timeout_ms=4000,
        idle_time_ms=600,
    ),
    FetchWaitStateAction(type="wait", until="state", state="load"),
    FetchJsAction(type="js", code="document.title", timeout_ms=100),
    FetchJsAction(type="js", code="1 + 1"),
]


class StubResponse:
    def __init__(self, data):
        self.data = data


class RecordingSyncTransport:
    def __init__(self):
        self.calls = []

    def post(self, url, data=None, files=None):
        self.calls.append({"url": url, "data": data})
        return StubResponse({"jobId": "fetch_123", "status": "completed"})


class RecordingAsyncTransport:
    def __init__(self):
        self.calls = []

    async def post(self, url, data=None, files=None):
        self.calls.append({"url": url, "data": data})
        return StubResponse({"jobId": "fetch_123", "status": "completed"})


class FakeSyncClient:
    def __init__(self):
        self.transport = RecordingSyncTransport()

    def _build_url(self, path):
        return f"https://api.example.com{path}"


class FakeAsyncClient:
    def __init__(self):
        self.transport = RecordingAsyncTransport()

    def _build_url(self, path):
        return f"https://api.example.com{path}"


def _legacy_params():
    return FetchParams(
        url="https://example.com",
        actions=FetchActionsOptions(
            mode="bestEffort", timeout_ms=60000, steps=LEGACY_STEPS
        ),
    )


def _mapping_params():
    return {
        "url": "https://example.com",
        "actions": {
            "mode": "bestEffort",
            "timeout_ms": 60000,
            "steps": STEPS_INPUT,
        },
    }


EXPECTED_ACTIONS = {"mode": "bestEffort", "timeoutMs": 60000, "steps": STEPS_WIRE}


@pytest.mark.parametrize("make_params", [_mapping_params, _legacy_params])
def test_sync_fetch_serializes_actions(make_params):
    client = FakeSyncClient()

    WebManager(client).fetch(make_params())

    call = client.transport.calls[0]
    assert call["url"].endswith("/web/fetch")
    assert call["data"] == {"url": "https://example.com", "actions": EXPECTED_ACTIONS}


@pytest.mark.anyio
@pytest.mark.parametrize("make_params", [_mapping_params, _legacy_params])
async def test_async_fetch_serializes_actions(make_params):
    client = FakeAsyncClient()

    await AsyncWebManager(client).fetch(make_params())

    call = client.transport.calls[0]
    assert call["url"].endswith("/web/fetch")
    assert call["data"] == {"url": "https://example.com", "actions": EXPECTED_ACTIONS}


def test_strict_mode_and_issue_example_serialize():
    client = FakeSyncClient()

    WebManager(client).fetch(
        {
            "url": "https://example.com",
            "actions": {
                "mode": "strict",
                "steps": [
                    {
                        "type": "wait",
                        "until": "selector",
                        "selector": "#app",
                        "timeout_ms": 5000,
                        "state": "visible",
                    },
                    {"type": "js", "code": "document.title"},
                ],
            },
        }
    )

    assert client.transport.calls[0]["data"]["actions"] == {
        "mode": "strict",
        "steps": [
            {
                "type": "wait",
                "until": "selector",
                "selector": "#app",
                "timeoutMs": 5000,
                "state": "visible",
            },
            {"type": "js", "code": "document.title"},
        ],
    }


def test_actions_are_omitted_when_not_given_and_empty_options_serialize_empty():
    client = FakeSyncClient()
    manager = WebManager(client)

    manager.fetch({"url": "https://example.com"})
    manager.fetch({"url": "https://example.com", "actions": {}})
    manager.fetch({"url": "https://example.com", "actions": {"steps": []}})

    assert client.transport.calls[0]["data"] == {"url": "https://example.com"}
    assert client.transport.calls[1]["data"]["actions"] == {}
    assert client.transport.calls[2]["data"]["actions"] == {"steps": []}


def test_action_steps_keep_their_variant():
    options = FetchActionsOptions(**{"steps": STEPS_INPUT})

    assert [type(step) for step in options.steps] == [type(s) for s in LEGACY_STEPS]


@pytest.mark.parametrize(
    "step",
    [
        {"type": "click"},
        {"type": "click", "selector": "#a", "button": "back"},
        {"type": "type", "selector": "#a"},
        {"type": "scroll"},
        {"type": "scroll", "to": "middle"},
        {"type": "scroll", "delta_y": 1, "to": "end"},
        {"type": "wait", "until": "duration"},
        {"type": "wait", "until": "duration", "duration_ms": 1, "timeout_ms": 1},
        {"type": "wait", "until": "selector"},
        {"type": "wait", "until": "selector", "selector": "#a", "state": "stable"},
        {"type": "wait", "until": "state", "state": "visible"},
        {"type": "wait", "until": "idle"},
        {"type": "js"},
        {"type": "hover", "selector": "#a"},
        {"type": "click", "selector": "#a", "timeoutMs": 10},
    ],
)
def test_invalid_action_steps_are_rejected(step):
    with pytest.raises(ValidationError):
        FetchActionsOptions(steps=[step])


@pytest.mark.parametrize("key", ["timeoutMs", "totalTimeoutMs", "continueOnError"])
def test_unknown_actions_keys_are_rejected(key):
    with pytest.raises(ValidationError):
        FetchActionsOptions(**{key: 1})


def test_invalid_actions_mode_is_rejected():
    with pytest.raises(ValidationError):
        FetchActionsOptions(mode="lenient")


def test_fetch_response_parses_action_replay():
    response = FetchResponse(
        **{
            "jobId": "job-1",
            "status": "completed",
            "data": {
                "markdown": "# Title",
                "actionReplay": {
                    "strictMode": False,
                    "failures": [
                        {
                            "stepIndex": 1,
                            "step": {"type": "click", "selector": "#missing"},
                            "pageUrlAtFailure": "https://example.com/page",
                            "timeoutMsApplied": 30000,
                            "timedOut": True,
                            "error": {"name": "TimeoutError", "message": "Timed out"},
                        },
                        {
                            "stepIndex": 2,
                            "step": {"type": "js", "code": "boom()"},
                            "timeoutMsApplied": 100,
                            "timedOut": False,
                            "error": {"message": "boom is not defined"},
                        },
                    ],
                    "results": [
                        {"stepIndex": 0, "value": {"title": "Example", "n": [1, 2]}},
                        {"stepIndex": 3, "value": None},
                        {"stepIndex": 4, "value": "42"},
                    ],
                },
            },
        }
    )

    replay = response.data.action_replay
    assert replay.strict_mode is False
    timed_out, errored = replay.failures
    assert timed_out.step_index == 1
    assert timed_out.step == {"type": "click", "selector": "#missing"}
    assert timed_out.page_url_at_failure == "https://example.com/page"
    assert timed_out.timeout_ms_applied == 30000
    assert timed_out.timed_out is True
    assert timed_out.error.name == "TimeoutError"
    assert timed_out.error.message == "Timed out"
    assert errored.page_url_at_failure is None
    assert errored.error.name is None
    assert [(r.step_index, r.value) for r in replay.results] == [
        (0, {"title": "Example", "n": [1, 2]}),
        (3, None),
        (4, "42"),
    ]
    assert response.data.model_dump(by_alias=True, exclude_none=True)[
        "actionReplay"
    ] == {
        "strictMode": False,
        "failures": [
            {
                "stepIndex": 1,
                "step": {"type": "click", "selector": "#missing"},
                "pageUrlAtFailure": "https://example.com/page",
                "timeoutMsApplied": 30000,
                "timedOut": True,
                "error": {"name": "TimeoutError", "message": "Timed out"},
            },
            {
                "stepIndex": 2,
                "step": {"type": "js", "code": "boom()"},
                "timeoutMsApplied": 100,
                "timedOut": False,
                "error": {"message": "boom is not defined"},
            },
        ],
        "results": [
            {"stepIndex": 0, "value": {"title": "Example", "n": [1, 2]}},
            {"stepIndex": 3},
            {"stepIndex": 4, "value": "42"},
        ],
    }


def test_fetch_response_without_action_replay_still_parses():
    response = FetchResponse(
        **{"jobId": "job-1", "status": "completed", "data": {"markdown": "# Title"}}
    )

    assert response.data.action_replay is None
