import asyncio
from types import SimpleNamespace

import httpx
import pytest

import hyperbrowser.client.managers.async_manager.sandbox as async_module
import hyperbrowser.client.managers.sync_manager.sandbox as sync_module
import hyperbrowser.sandbox_common as common_module
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import CreateSandboxParams

from .test_sandbox_wire_contract import SANDBOX_DETAIL_PAYLOAD


def answer(status, payload, retry_after=None):
    return httpx.Response(
        status,
        json=payload,
        headers={"Retry-After": retry_after} if retry_after else {},
        request=httpx.Request("POST", "https://api.hyperbrowser.ai/api/sandbox"),
    )


CREATED = answer(200, SANDBOX_DETAIL_PAYLOAD)
STARTING = answer(
    429,
    {"code": "SPOT_WORKERS_STARTING", "message": "starting", "retryable": True},
    "5",
)


@pytest.fixture(params=["sync", "async"])
def create(request, monkeypatch):
    """Runs one create against fixed answers, on a clock that only sleeps move."""

    def run(
        answers,
        params=None,
        on_sleep=None,
        oversleep=0,
        set_back=0,
        timeout=30,
        **options,
    ):
        params = params or {"image_name": "node"}
        clock = SimpleNamespace(wall=1000.0, monotonic=50.0)
        seen = SimpleNamespace(pauses=[], timeouts=[], bodies=[], error=None)
        left = list(answers)

        def respond(method, url, **kwargs):
            seen.timeouts.append(kwargs.get("timeout"))
            seen.bodies.append(kwargs["json"])
            clock.wall -= set_back
            return left.pop(0)

        def sleep(seconds):
            seen.pauses.append(seconds)
            if on_sleep:
                on_sleep()
            clock.monotonic += seconds
            clock.wall += seconds + oversleep

        async def respond_async(*args, **kwargs):
            return respond(*args, **kwargs)

        async def sleep_async(seconds):
            sleep(seconds)

        is_async = request.param == "async"
        module = async_module if is_async else sync_module
        fake_time = SimpleNamespace(
            time=lambda: clock.wall, monotonic=lambda: clock.monotonic, sleep=sleep
        )
        monkeypatch.setattr(module, "time", fake_time)
        monkeypatch.setattr(common_module, "time", fake_time)
        client = SimpleNamespace(
            timeout=timeout or 30,
            config=SimpleNamespace(runtime_proxy_override=None),
            transport=SimpleNamespace(
                client=SimpleNamespace(
                    request=respond_async if is_async else respond,
                    timeout=httpx.Timeout(timeout),
                )
            ),
            _build_url=lambda path: "https://api.hyperbrowser.ai/api" + path,
        )
        manager = module.SandboxManager(client)
        try:
            if is_async:
                monkeypatch.setattr(module.asyncio, "sleep", sleep_async)
                asyncio.new_event_loop().run_until_complete(
                    manager.create(params, **options)
                )
            else:
                manager.create(params, **options)
        except HyperbrowserError as error:
            seen.error = error
        assert not left, "answers left over"
        return seen

    return run


def test_create_waits_until_a_worker_has_room(create):
    seen = create([STARTING, STARTING, CREATED])
    assert seen.error is None
    # Never sooner than asked, because the API counts who waits.
    assert len(seen.pauses) == 2 and all(5 <= p <= 6.25 for p in seen.pauses)
    # Only a create that waited gets more time to answer.
    assert seen.timeouts == [None, 120.0, 120.0]


def test_create_gives_up_in_time_and_keeps_the_reason(create):
    seen = create([STARTING, STARTING], max_wait=9)
    assert seen.error.code == "SPOT_WORKERS_STARTING"
    assert len(seen.pauses) == 1


@pytest.mark.parametrize(
    "response",
    [
        answer(429, {"message": "Maximum number of active sessions (10) reached"}),
        answer(429, {"message": "Too many requests"}, "5"),
        answer(429, {"code": "OTHER", "message": "x", "retryable": True}),
        answer(
            409,
            {"code": "SPOT_IMAGE_UNSUPPORTED", "message": "x", "retryable": False},
            "5",
        ),
        answer(
            503,
            {
                "code": "SANDBOX_LAUNCH_UNCONFIRMED",
                "message": "x",
                "sandboxId": "sbx",
                "retryable": False,
            },
        ),
    ],
)
def test_create_does_not_repeat_other_failures(create, response):
    seen = create([response])
    assert seen.error.status_code == response.status_code
    assert seen.pauses == []


def test_create_does_not_wait_if_told_so(create):
    seen = create([STARTING], max_wait=0)
    assert seen.error.code == "SPOT_WORKERS_STARTING"


def test_every_attempt_sends_the_same_request(create):
    hosts = (host for host in ["10.0.0.0/8"])
    seen = create(
        [STARTING, CREATED],
        params={"image_name": "node", "deny_out": hosts},
    )
    assert seen.error is None
    assert len(seen.bodies) == 2 and seen.bodies[0] == seen.bodies[1]
    assert "10.0.0.0/8" in str(seen.bodies[1])


def test_create_does_not_repeat_when_it_wakes_up_too_late(create):
    seen = create([STARTING], oversleep=3600)
    assert seen.error.code == "SPOT_WORKERS_STARTING"


@pytest.mark.parametrize("max_wait, pauses", [(0, 0), (9, 1)])
def test_a_clock_that_is_set_back_does_not_extend_the_wait(create, max_wait, pauses):
    seen = create([STARTING] * (pauses + 1), set_back=100, max_wait=max_wait)
    assert seen.error.code == "SPOT_WORKERS_STARTING"
    assert len(seen.pauses) == pauses


def test_a_client_without_a_timeout_stays_without_one(create):
    seen = create([STARTING, CREATED], timeout=None)
    assert seen.error is None
    assert seen.timeouts == [None, None]


def test_create_waits_as_long_as_asked_or_not_at_all(create):
    slow = answer(429, {"message": "starting", "retryable": True}, "90")
    seen = create([slow, CREATED])
    assert seen.error is None
    assert 90 <= seen.pauses[0] <= 112.5
    seen = create([slow], max_wait=80)
    assert seen.error.status_code == 429 and seen.pauses == []


def test_create_does_not_wait_for_an_endless_retry_after(create):
    endless = answer(429, {"message": "starting", "retryable": True}, "inf")
    seen = create([endless], max_wait=float("inf"))
    assert seen.error.status_code == 429 and seen.pauses == []


def test_a_changed_params_object_does_not_change_the_repeat(create):
    params = CreateSandboxParams(image_name="node", deny_out=["10.0.0.0/8"])
    seen = create(
        [STARTING, CREATED], params=params, on_sleep=lambda: params.deny_out.clear()
    )
    assert "10.0.0.0/8" in str(seen.bodies[1])
    assert seen.bodies[0] == seen.bodies[1]


@pytest.mark.parametrize("max_wait", [None, -1, float("nan")])
def test_create_refuses_a_wait_that_never_ends(create, max_wait):
    with pytest.raises(ValueError, match="max_wait"):
        create([], max_wait=max_wait)
