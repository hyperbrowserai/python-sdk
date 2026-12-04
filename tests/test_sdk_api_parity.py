import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
import pytest

from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.models import (
    AgentTaskListParams,
    AgentTaskListResponse,
    BatchDeleteProfilesParams,
    BrowserUseLlm,
    SandboxRuntimeBrowserAuthResponse,
    SessionConsoleParams,
    SessionNetworkParams,
    StartTaskParams,
    TaskLlm,
    UpdateProfileParams,
)


def _response(
    method: str,
    url: str,
    payload: Dict[str, Any],
    status_code: int = 200,
) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=payload,
        request=httpx.Request(method, url),
    )


class _RecordingSyncClient:
    def __init__(self, responses: List[Dict[str, Any]]):
        self.responses = list(responses)
        self.calls: List[Tuple[str, str, Dict[str, Any]]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> httpx.Response:
        self.calls.append(
            (
                method,
                url,
                {"params": params, "json": json, "headers": headers},
            )
        )
        return _response(method, url, self.responses.pop(0))

    def get(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        follow_redirects: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        return self.request("GET", url, params=params)

    def post(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> httpx.Response:
        return self.request("POST", url, json=json)

    def put(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> httpx.Response:
        return self.request("PUT", url, json=json)

    def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", url)


class _RecordingAsyncClient(_RecordingSyncClient):
    async def request(self, *args: Any, **kwargs: Any) -> httpx.Response:
        return super().request(*args, **kwargs)

    async def get(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        follow_redirects: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        return await self.request("GET", url, params=params)

    async def post(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> httpx.Response:
        return await self.request("POST", url, json=json)

    async def put(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> httpx.Response:
        return await self.request("PUT", url, json=json)

    async def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("DELETE", url)


def test_task_llm_synced_with_browser_use_llm():
    assert TaskLlm is BrowserUseLlm


def test_agent_task_list_response_accepts_optional_pagination_and_parses_datetime():
    parsed = AgentTaskListResponse(
        tasks=[
            {
                "id": "job_1",
                "createdAt": "2026-05-14T12:00:00Z",
                "status": "completed",
                "task": "check status",
            }
        ]
    )
    assert parsed.total_count is None
    assert parsed.page is None
    assert parsed.per_page is None
    assert isinstance(parsed.tasks[0].created_at, datetime)


def test_session_network_params_accepts_int_and_str_status_codes():
    params = SessionNetworkParams(status_codes=[200, "4xx", 500])
    dumped = params.model_dump(exclude_none=True, by_alias=True)
    assert dumped == {"statusCodes": [200, "4xx", 500]}


def test_sync_parity_methods_wire_contract():
    client = Hyperbrowser(api_key="test-key", base_url="https://api.example.com")
    fake = _RecordingSyncClient(
        [
            {
                "id": "prof_1",
                "name": "renamed",
                "teamId": "team_1",
                "createdAt": "2026-05-14T12:00:00Z",
                "updatedAt": "2026-05-14T12:00:00Z",
            },
            {"success": True},
            {"success": True},
            {"token": "tok_1", "tokenExpiresAt": "2026-05-14T12:30:00Z"},
            {
                "id": "sess_1",
                "status": "active",
                "duration": 10,
                "proxyBytesUsed": 0,
                "region": "us-central",
                "settings": [],
            },
            {"creditUsage": 1.5},
            {"metrics": [], "displayedMetrics": ["cpu"]},
            {"consoleLogs": [], "pages": []},
            {"networkCalls": [], "pages": []},
            {
                "runtime": {
                    "transport": "regional_proxy",
                    "host": "rt.example.com",
                    "baseUrl": "https://rt.example.com",
                },
                "allowedOrigin": "https://app.example.com",
                "capabilities": ["terminal"],
                "bootstrapUrl": "https://rt.example.com/bootstrap",
            },
            {"jobId": "task_1"},
            {"tasks": []},
            {"tasks": []},
            {"tasks": []},
            {"tasks": []},
        ]
    )
    client.transport.client = fake  # type: ignore[assignment]

    profile = client.profiles.update("prof_1", {"name": "renamed"})
    assert profile.name == "renamed"
    deleted = client.profiles.delete_many(
        BatchDeleteProfilesParams(ids=["prof_1", "prof_2"])
    )
    assert deleted.success is True

    assert client.sessions.stop_all().success is True
    assert client.sessions.get_logs_token("sess_1").token == "tok_1"
    assert client.sessions.get_info("sess_1").id == "sess_1"
    assert client.sessions.get_credit_usage("sess_1").credit_usage == 1.5
    assert client.sessions.get_metrics("sess_1").displayed_metrics == ["cpu"]
    client.sessions.get_console_logs(
        "sess_1",
        {"log_levels": ["error"], "limit": 20},
    )
    client.sessions.get_network_logs(
        "sess_1",
        {"methods": ["GET"], "status_codes": [200, "5xx"]},
    )

    auth = client.sandboxes.get_runtime_browser_auth(
        "sb/1", "https://app.example.com"
    )
    assert isinstance(auth, SandboxRuntimeBrowserAuthResponse)
    assert auth.allowed_origin == "https://app.example.com"

    started = client.agents.task.start({"task": "do work", "llm": "claude-sonnet-5"})
    assert started.job_id == "task_1"
    client.agents.task.list({"page": 1, "limit": 5})
    client.agents.grok_computer_use.list(AgentTaskListParams(page=2))
    client.agents.jev_computer_use.list({"limit": 3})
    client.agents.meta_computer_use.list()

    assert fake.calls[0][0:2] == ("PUT", "https://api.example.com/api/profile/prof_1")
    assert fake.calls[1][0:2] == ("DELETE", "https://api.example.com/api/profiles")
    assert fake.calls[1][2]["json"] == {"ids": ["prof_1", "prof_2"]}
    assert fake.calls[2][0:2] == ("PUT", "https://api.example.com/api/sessions/stop")
    assert fake.calls[7][2]["params"] == {"logLevels": ["error"], "limit": 20}
    assert fake.calls[8][2]["params"] == {
        "methods": ["GET"],
        "statusCodes": [200, "5xx"],
    }
    assert fake.calls[9][0:2] == (
        "POST",
        "https://api.example.com/api/sandbox/sb%2F1/runtime/browser-auth",
    )
    assert fake.calls[9][2]["headers"] == {"Origin": "https://app.example.com"}
    assert fake.calls[10][0:2] == ("POST", "https://api.example.com/api/task")
    assert fake.calls[11][0:2] == ("GET", "https://api.example.com/api/task")
    assert fake.calls[12][0:2] == (
        "GET",
        "https://api.example.com/api/task/grok-computer-use",
    )
    assert fake.calls[13][0:2] == ("GET", "https://api.example.com/api/task/jev")
    assert fake.calls[14][0:2] == (
        "GET",
        "https://api.example.com/api/task/meta-computer-use",
    )


def test_async_parity_methods_wire_contract():
    async def run() -> None:
        client = AsyncHyperbrowser(
            api_key="test-key", base_url="https://api.example.com"
        )
        fake = _RecordingAsyncClient(
            [
                {
                    "id": "prof_1",
                    "name": "renamed",
                    "teamId": "team_1",
                    "createdAt": "2026-05-14T12:00:00Z",
                    "updatedAt": "2026-05-14T12:00:00Z",
                },
                {"success": True},
                {"consoleLogs": [], "pages": []},
                {"networkCalls": [], "pages": []},
                {
                    "runtime": {
                        "transport": "regional_proxy",
                        "host": "rt.example.com",
                        "baseUrl": "https://rt.example.com",
                    },
                    "allowedOrigin": "https://app.example.com",
                    "capabilities": ["terminal"],
                    "bootstrapUrl": "https://rt.example.com/bootstrap",
                },
                {"jobId": "task_1"},
                {"tasks": []},
            ]
        )
        client.transport.client = fake  # type: ignore[assignment]

        await client.profiles.update("prof_1", UpdateProfileParams(name="renamed"))
        await client.profiles.delete_many({"ids": ["prof_1"]})
        await client.sessions.get_console_logs(
            "sess_1", SessionConsoleParams(search="warn")
        )
        await client.sessions.get_network_logs(
            "sess_1", SessionNetworkParams(status_codes=[404])
        )
        auth = await client.sandboxes.get_runtime_browser_auth(
            "sb/1", "https://app.example.com"
        )
        assert auth.bootstrap_url == "https://rt.example.com/bootstrap"
        await client.agents.task.start(StartTaskParams(task="do work"))
        await client.agents.task.list()

        assert fake.calls[1][0:2] == ("DELETE", "https://api.example.com/api/profiles")
        assert fake.calls[1][2]["json"] == {"ids": ["prof_1"]}
        assert fake.calls[3][2]["params"] == {"statusCodes": [404]}
        assert fake.calls[4][0:2] == (
            "POST",
            "https://api.example.com/api/sandbox/sb%2F1/runtime/browser-auth",
        )
        assert fake.calls[4][2]["headers"] == {"Origin": "https://app.example.com"}

    asyncio.run(run())


@pytest.mark.parametrize(
    "attr",
    [
        "browser_use",
        "claude_computer_use",
        "cua",
        "gemini_computer_use",
        "grok_computer_use",
        "hyper_agent",
        "jev_computer_use",
        "meta_computer_use",
        "task",
    ],
)
def test_all_agent_managers_expose_list(attr: str):
    sync_client = Hyperbrowser(api_key="test-key")
    async_client = AsyncHyperbrowser(api_key="test-key")
    assert callable(getattr(getattr(sync_client.agents, attr), "list"))
    assert callable(getattr(getattr(async_client.agents, attr), "list"))
