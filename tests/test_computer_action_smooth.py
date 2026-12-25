import asyncio
import inspect
from types import SimpleNamespace

import httpx
import pytest

from hyperbrowser.client.managers.async_manager.computer_action import (
    ComputerActionManager as AsyncComputerActionManager,
)
from hyperbrowser.client.managers.sync_manager.computer_action import (
    ComputerActionManager,
)

SESSION = SimpleNamespace(computer_action_endpoint="https://session.example/action")


@pytest.fixture
def http_client():
    return SimpleNamespace(timeout=httpx.Timeout(10))


@pytest.fixture(params=[ComputerActionManager, AsyncComputerActionManager])
def send(request, http_client):
    """Runs an action and returns the body and the timeout that were sent."""
    calls = []

    def post(endpoint, *, data, timeout=None):
        calls.append((data, timeout))
        return SimpleNamespace(data={"success": True})

    async def async_post(endpoint, **kwargs):
        return post(endpoint, **kwargs)

    is_async = request.param is AsyncComputerActionManager
    transport = SimpleNamespace(
        post=async_post if is_async else post, client=http_client
    )
    manager = request.param(SimpleNamespace(transport=transport))

    def run(name, *args, **kwargs):
        result = getattr(manager, name)(SESSION, *args, **kwargs)
        if inspect.isawaitable(result):
            asyncio.run(result)
        return calls.pop()

    return run


@pytest.mark.parametrize(
    "name, args",
    [
        ("move_mouse", (1, 2)),
        ("click", (1, 2)),
        ("scroll", (1, 2, 0, 100)),
        ("drag", ([{"x": 1, "y": 2}, {"x": 3, "y": 4}],)),
    ],
)
def test_pointer_actions_send_smooth_and_duration(send, name, args):
    plain, timeout = send(name, *args)
    assert timeout is None
    body, timeout = send(name, *args, smooth=True, duration_ms=5000)
    assert body == {**plain, "smooth": True, "durationMs": 5000}
    assert timeout.read >= 10 + 5 + 2


def test_mouse_down_sends_a_position_with_smooth(send):
    plain, _ = send("mouse_down")
    assert plain == {
        "action": "mouse_down",
        "button": "left",
        "returnScreenshot": False,
    }
    body, _ = send("mouse_down", x=5, y=6, smooth=True)
    assert body == {**plain, "x": 5, "y": 6, "smooth": True}


def test_typing_sends_its_pacing(send):
    plain, timeout = send("type_text", "x" * 5000)
    assert timeout is None
    assert plain == {
        "action": "type_text",
        "text": "x" * 5000,
        "returnScreenshot": False,
    }
    body, _ = send("type_text", "hi", smooth=True, typo_chance=0.05)
    assert body["smooth"] is True and body["typoChance"] == 0.05
    body, _ = send("type_text", "hi", delay_ms=20)
    assert body["delayMs"] == 20 and "smooth" not in body


def test_the_request_timeout_outlasts_slow_typing(send):
    assert send("type_text", "x" * 100, delay_ms=1000)[1].read >= 10 + 100
    assert send("type_text", "x" * 100, delay_ms=0)[1].read > 10
    assert send("type_text", "." * 100, smooth=True)[1].read >= 10 + 52.5
    # The session accepts up to an estimated 15 minutes, so 20 leaves room.
    assert send("type_text", "x" * 20_000, delay_ms=1000)[1].read == 10 + 1200


def test_a_disabled_timeout_stays_disabled(send, http_client):
    http_client.timeout = httpx.Timeout(None)
    assert send("type_text", "x" * 100, smooth=True)[1] is None


def test_only_the_read_timeout_grows(send, http_client):
    http_client.timeout = httpx.Timeout(10, connect=1, write=2, pool=None)
    timeout = send("type_text", "x" * 100, delay_ms=1000)[1]
    assert timeout.read >= 10 + 100
    assert (timeout.connect, timeout.write, timeout.pool) == (1, 2, None)
