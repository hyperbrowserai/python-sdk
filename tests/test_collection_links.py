"""Hosted links that collect a login from an end user into a vault."""

import json

import pytest

from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import (
    CollectionFieldParams,
    CreateCollectionLinkParams,
    Secret,
)
from tests.test_credentials import mock_clients, respond
from tests.test_secrets import _secret
from tests.test_vaults import STORED_VAULT, VAULT_ID

LINK_ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
URL = "https://connect.example.com/collect#one-time-token"


def _link(status="pending", **overrides):
    return dict(
        {
            "id": LINK_ID,
            "vaultId": VAULT_ID,
            "status": status,
            "siteName": None,
            "fields": [
                {
                    "entry": "PASSWORD",
                    "type": "password",
                    "required": True,
                    "allowedOrigins": ["https://github.com"],
                }
            ],
            "successUrl": None,
            "errorUrl": None,
            "expiresAt": "2030-01-01T00:00:00.000Z",
            "completedAt": None,
            "createdAt": "2029-12-31T23:30:00.000Z",
        },
        **overrides,
    )


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def sdk(request):
    yield from mock_clients(request.param)


@pytest.mark.parametrize("legacy", [False, True])
def test_create_sends_the_wire_shape_and_hides_the_url(sdk, legacy):
    client, call, calls, outcomes = sdk
    respond(outcomes, {"vaults": [STORED_VAULT]})
    respond(outcomes, _link(url=URL), 201)
    params = {
        "fields": [
            {"entry": "PASSWORD", "type": "password"},
            {"entry": "OTP", "type": "totp", "required": False, "label": "Code"},
        ],
        "allowed_origins": ["https://github.com"],
        "site_name": "GitHub",
        "expires_in_seconds": 600,
        "success_url": "https://app.example.com/done",
    }
    if legacy:
        fields = [CollectionFieldParams(**field) for field in params["fields"]]
        params = CreateCollectionLinkParams(**dict(params, fields=fields))
    link = call(client.vaults.collection_links.create, "github-login", params)

    assert calls[1].method == "POST"
    assert calls[1].url.path == f"/api/vaults/{VAULT_ID}/collection-links"
    assert json.loads(calls[1].content) == {
        "fields": [
            {"entry": "PASSWORD", "type": "password"},
            {"entry": "OTP", "type": "totp", "required": False, "label": "Code"},
        ],
        "allowedOrigins": ["https://github.com"],
        "siteName": "GitHub",
        "expiresInSeconds": 600,
        "successUrl": "https://app.example.com/done",
    }
    assert link.url == URL
    assert "one-time-token" not in repr(link)
    assert link.fields[0].allowed_origins == ["https://github.com"]


def test_list_get_and_revoke(sdk):
    client, call, calls, outcomes = sdk
    links = client.vaults.collection_links
    respond(outcomes, STORED_VAULT)
    respond(outcomes, {"collectionLinks": [_link()], "totalCount": 1})
    respond(outcomes, _link("completed", completedAt="2029-12-31T23:40:00.000Z"))
    respond(outcomes, _link("revoked"))

    assert call(links.list, VAULT_ID, {"page": 2}).collection_links[0].id == LINK_ID
    assert call(links.get, LINK_ID).completed_at is not None
    assert call(links.revoke, LINK_ID).status == "revoked"
    assert [(c.method, c.url.path) for c in calls[1:]] == [
        ("GET", f"/api/vaults/{VAULT_ID}/collection-links"),
        ("GET", f"/api/collection-links/{LINK_ID}"),
        ("DELETE", f"/api/collection-links/{LINK_ID}"),
    ]
    assert calls[1].url.params["page"] == "2"
    with pytest.raises(HyperbrowserError, match="link ID is required"):
        call(links.get, " ")


@pytest.mark.parametrize("status", ["completed", "expired", "revoked"])
def test_waiting_returns_the_finished_link(sdk, status):
    client, call, calls, outcomes = sdk
    for current in ("pending", "pending", status):
        respond(outcomes, _link(current))
    wait = client.vaults.collection_links.wait_for_completion
    assert call(wait, LINK_ID, poll_interval=0.001).status == status
    assert len(calls) == 3


class _ScriptedControl:
    """Answers requests from ``outcomes``, repeating the last one."""

    def __init__(self, is_async, outcomes):
        self.calls = 0
        self._outcomes = outcomes
        self._request = self._async_request if is_async else self._next

    def _next(self, *args, **kwargs):
        self.calls += 1
        outcome = self._outcomes[min(self.calls, len(self._outcomes)) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def _async_request(self, *args, **kwargs):
        return self._next()


def _wait(sdk, outcomes, **kwargs):
    client, call, _, _ = sdk
    links = client.vaults.collection_links
    control = _ScriptedControl("async_manager" in type(links).__module__, outcomes)
    links._control = control
    try:
        result = call(links.wait_for_completion, LINK_ID, poll_interval=0.001, **kwargs)
    except HyperbrowserError as error:
        result = error
    return result, control.calls


def test_waiting_survives_a_brief_outage_only(sdk):
    outage = HyperbrowserError("unavailable", status_code=503, retryable=True)
    done, _ = _wait(sdk, [_link(), outage, outage, _link("completed")])
    assert done.status == "completed"

    error, calls = _wait(sdk, [outage])
    assert (error.status_code, calls) == (503, 5)

    missing = HyperbrowserError("not found", status_code=404, retryable=False)
    error, calls = _wait(sdk, [missing])
    assert (error.status_code, calls) == (404, 1)


def test_waiting_stops_at_the_timeout(sdk):
    error, _ = _wait(sdk, [_link()], timeout=0.01)
    assert error.code == "wait_timeout"


def test_collected_secrets_say_so():
    collected = Secret(**dict(_secret(), browserOnly=True, collectedAs="password"))
    assert (collected.browser_only, collected.collected_as) == (True, "password")
    # API versions before collection links send neither.
    assert Secret(**_secret()).browser_only is False
