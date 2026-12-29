import asyncio
from types import SimpleNamespace

import httpx
import pytest

import hyperbrowser.client.managers.async_manager.sandbox as async_module
import hyperbrowser.client.managers.sync_manager.sandbox as sync_module
from hyperbrowser.exceptions import HyperbrowserError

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

    def run(answers, **options):
        clock = SimpleNamespace(now=1000.0)
        seen = SimpleNamespace(pauses=[], timeouts=[], error=None)
        left = list(answers)

        def respond(method, url, **kwargs):
            seen.timeouts.append(kwargs.get("timeout"))
            return left.pop(0)

        def sleep(seconds):
            seen.pauses.append(seconds)
            clock.now += seconds

        async def respond_async(*args, **kwargs):
            return respond(*args, **kwargs)

        async def sleep_async(seconds):
            sleep(seconds)

        is_async = request.param == "async"
        module = async_module if is_async else sync_module
        monkeypatch.setattr(
            module, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep)
        )
        client = SimpleNamespace(
            timeout=30,
            config=SimpleNamespace(runtime_proxy_override=None),
            transport=SimpleNamespace(
                client=SimpleNamespace(request=respond_async if is_async else respond)
            ),
            _build_url=lambda path: "https://api.hyperbrowser.ai/api" + path,
        )
        manager = module.SandboxManager(client)
        try:
            if is_async:
                monkeypatch.setattr(module.asyncio, "sleep", sleep_async)
                asyncio.new_event_loop().run_until_complete(
                    manager.create({"image_name": "node"}, **options)
                )
            else:
                manager.create({"image_name": "node"}, **options)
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
