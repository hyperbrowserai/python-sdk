import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

import hyperbrowser.workload_identity as workload_identity
from hyperbrowser import AsyncHyperbrowser, Hyperbrowser, HyperbrowserError

BASE_URL = "https://api.example.test"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in (
        "HYPERBROWSER_API_KEY",
        "HYPERBROWSER_WORKLOAD_IDENTITY_RULE_ID",
        "HYPERBROWSER_IDENTITY_TOKEN_FILE",
        "ACTIONS_ID_TOKEN_REQUEST_URL",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def api(monkeypatch):
    """Answers both clients, and records what they sent."""
    api = SimpleNamespace(calls=[], refusal=None, status=200)

    def handle(request: httpx.Request) -> httpx.Response:
        api.calls.append(request)
        if request.url.host == "github.test":
            return httpx.Response(200, json={"value": "github-token"})
        if request.url.path != "/api/workload-identity/token":
            return httpx.Response(api.status, json={})
        if api.refusal:
            return api.refusal
        token = f"hbwl_{len(api.exchanges())}"
        return httpx.Response(200, json={"accessToken": token, "expiresIn": 300})

    api.exchanges = lambda: [
        json.loads(call.content)
        for call in api.calls
        if call.url.path == "/api/workload-identity/token"
    ]
    api.last_key = lambda: api.calls[-1].headers.get("x-api-key")
    transport = httpx.MockTransport(handle)
    for name in ("Client", "AsyncClient"):
        original = getattr(httpx, name)
        monkeypatch.setattr(
            httpx,
            name,
            lambda original=original, **kwargs: original(transport=transport, **kwargs),
        )
    return api


@pytest.fixture(params=["sync", "async"])
def call(request, api):
    """Creates a client with the arguments and returns a way to use it."""

    def create(**kwargs):
        if request.param == "sync":
            client = Hyperbrowser(base_url=BASE_URL, **kwargs)
            return lambda: client.transport.get(f"{BASE_URL}/api/x")
        client = AsyncHyperbrowser(base_url=BASE_URL, **kwargs)
        return lambda: asyncio.run(client.transport.get(f"{BASE_URL}/api/x"))

    return create


def test_exchanges_once_and_refreshes_before_expiry(api, call, monkeypatch):
    now = 1000.0
    monkeypatch.setattr(workload_identity.time, "time", lambda: now)
    send = call(workload_identity_rule_id="rule-1", get_identity_token=lambda: "mine")
    send()
    send()
    assert api.exchanges() == [{"ruleId": "rule-1", "identityToken": "mine"}]
    assert "x-api-key" not in api.calls[0].headers
    assert api.last_key() == "hbwl_1"
    assert api.calls[0].extensions["timeout"]["read"] == 30

    now += 239
    send()
    assert api.last_key() == "hbwl_1"
    now += 2
    send()
    assert api.last_key() == "hbwl_2"


def test_uses_github_when_only_the_rule_is_set(api, call, monkeypatch):
    monkeypatch.setenv("HYPERBROWSER_WORKLOAD_IDENTITY_RULE_ID", "rule-env")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://github.test/t?v=1")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "request-token")
    call()()
    assert dict(api.calls[0].url.params) == {
        "v": "1",
        "audience": "https://api.hyperbrowser.ai",
    }
    assert api.calls[0].headers["authorization"] == "Bearer request-token"
    assert api.exchanges() == [{"ruleId": "rule-env", "identityToken": "github-token"}]


def test_reads_the_token_file(api, call, monkeypatch, tmp_path):
    path = tmp_path / "token"
    path.write_text("file-token\n")
    monkeypatch.setenv("HYPERBROWSER_IDENTITY_TOKEN_FILE", str(path))
    call(workload_identity_rule_id="r")()
    assert api.exchanges()[0]["identityToken"] == "file-token"


def test_api_key_wins_unless_only_the_rule_was_passed(api, call, monkeypatch):
    monkeypatch.setenv("HYPERBROWSER_WORKLOAD_IDENTITY_RULE_ID", "rule-env")
    monkeypatch.setenv("HYPERBROWSER_API_KEY", "env-key")
    call()()
    assert api.exchanges() == []
    assert api.last_key() == "env-key"
    call(workload_identity_rule_id="r", get_identity_token=lambda: "t")()
    assert api.last_key() == "hbwl_1"


def test_reports_a_refusal_and_tries_again_next_time(api, call):
    send = call(workload_identity_rule_id="r", get_identity_token=lambda: "t")
    api.refusal = httpx.Response(
        401, json={"error": "IDENTITY_TOKEN_REJECTED", "message": "Wrong ref claim"}
    )
    with pytest.raises(HyperbrowserError, match="Wrong ref claim") as caught:
        send()
    assert caught.value.status_code == 401
    assert caught.value.code == "IDENTITY_TOKEN_REJECTED"
    assert len(api.calls) == 1
    api.refusal = None
    send()
    assert api.last_key().startswith("hbwl_")


def test_signs_in_again_after_the_api_rejects_the_token(api, call):
    send = call(workload_identity_rule_id="r", get_identity_token=lambda: "t")
    api.status = 401
    with pytest.raises(HyperbrowserError):
        send()
    api.status = 200
    send()
    assert api.last_key() == "hbwl_2"


def test_says_how_to_provide_an_identity_token(api, call):
    with pytest.raises(HyperbrowserError, match="id-token: write"):
        call(workload_identity_rule_id="r")()


def test_a_key_or_rule_is_required(call):
    with pytest.raises(HyperbrowserError, match="API key must be provided"):
        call()
