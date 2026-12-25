import asyncio
import json

import httpx
import pytest

from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import CreateSessionParams, SessionListParams

SESSION = {
    "id": "session",
    "name": "checkout-bot",
    "tags": {"my_key": "a", "MyKey": "b"},
    "teamId": "team",
    "status": "active",
    "createdAt": "2026-01-01T00:00:00Z",
    "updatedAt": "2026-01-01T00:00:00Z",
    "sessionUrl": "https://example.com",
    "proxyDataConsumed": "0",
    "liveUrl": "https://example.com/live",
    "token": "token",
    "launchState": {"startUrl": "https://example.com/start"},
}


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def sdk(request):
    """Exercise the same wire contract through both public clients and transports."""
    is_async = request.param
    loop = asyncio.new_event_loop()
    client = (AsyncHyperbrowser if is_async else Hyperbrowser)(api_key="test-key")
    replies = []
    calls = []

    def handler(req):
        calls.append(req)
        return replies.pop(0)

    def call(method, *args, **kwargs):
        result = method(*args, **kwargs)
        return loop.run_until_complete(result) if is_async else result

    call(client.transport.close)
    client.transport.client = (httpx.AsyncClient if is_async else httpx.Client)(
        transport=httpx.MockTransport(handler)
    )
    if is_async:
        client.transport._closed = False
    yield client, call, replies, calls
    call(client.close)
    loop.close()


@pytest.mark.parametrize("legacy", [False, True])
def test_create_sends_labels_and_start_url(sdk, legacy):
    client, call, replies, calls = sdk
    params = {
        "name": "checkout-bot",
        "tags": {"my_key": "a", "MyKey": "b", "team/env": ""},
        "start_url": "https://example.com/start?a=1",
    }
    replies.append(httpx.Response(200, json=SESSION))
    session = call(
        client.sessions.create, CreateSessionParams(**params) if legacy else params
    )

    body = json.loads(calls[0].content)
    assert body["name"] == params["name"]
    # Tag keys belong to the caller and are never renamed to camelCase.
    assert body["tags"] == params["tags"]
    assert body["startUrl"] == params["start_url"]
    assert session.name == "checkout-bot"
    assert session.tags == SESSION["tags"]
    assert session.launch_state.start_url == "https://example.com/start"


def test_create_without_labels_does_not_send_them(sdk):
    client, call, replies, calls = sdk
    replies.append(httpx.Response(200, json=SESSION))
    call(client.sessions.create, {})
    assert not {"name", "tags", "startUrl"} & json.loads(calls[0].content).keys()


def test_name_in_use_reports_its_code(sdk):
    client, call, replies, _ = sdk
    error = {"message": "in use", "code": "SESSION_NAME_IN_USE", "sessionId": "other"}
    replies.append(httpx.Response(409, json=error))
    with pytest.raises(HyperbrowserError) as raised:
        call(client.sessions.create, {"name": "taken"})
    assert raised.value.status_code == 409
    assert raised.value.code == "SESSION_NAME_IN_USE"
    assert raised.value.details["sessionId"] == "other"


@pytest.mark.parametrize("legacy", [False, True])
def test_list_filters_by_name_and_repeats_tag(sdk, legacy):
    client, call, replies, calls = sdk
    params = {"name": "checkout-bot", "tag": ["env:prod", "url:a:b"]}
    page = {"sessions": [SESSION], "totalCount": 1, "page": 1, "perPage": 10}
    replies.extend([httpx.Response(200, json=page), httpx.Response(200, json=page)])
    result = call(
        client.sessions.list, SessionListParams(**params) if legacy else params
    )
    assert result.sessions[0].name == "checkout-bot"
    assert calls[0].url.params["name"] == "checkout-bot"
    assert calls[0].url.params.get_list("tag") == ["env:prod", "url:a:b"]

    call(client.sessions.list, {"tag": "env"})
    assert calls[1].url.params.get_list("tag") == ["env"]
    assert "name" not in calls[1].url.params


def test_update_tags_replaces_the_tags_by_name_or_id(sdk):
    client, call, replies, calls = sdk
    replies.append(httpx.Response(200, json={**SESSION, "tags": {}}))
    session = call(client.sessions.update_tags, "checkout-bot", {"my_key": "a"})
    assert session.tags == {}
    assert calls[0].method == "PUT"
    assert calls[0].url.path == "/api/session/checkout-bot/tags"
    assert json.loads(calls[0].content) == {"tags": {"my_key": "a"}}
