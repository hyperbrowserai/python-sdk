import asyncio
from unittest.mock import AsyncMock, MagicMock

from hyperbrowser.client.managers.sync_manager.sandbox import (
    SandboxManager as SyncSandboxManager,
)
from hyperbrowser.client.managers.async_manager.sandbox import (
    SandboxManager as AsyncSandboxManager,
)
from hyperbrowser.models.sandbox import (
    CreateSandboxParams,
    SandboxResumeParams,
    SandboxTimeoutUpdateParams,
)


def _wire_detail(**overrides):
    base = {
        "id": "sbx_123",
        "teamId": "team_1",
        "status": "active",
        "endTime": None,
        "startTime": 1_700_000_000_000,
        "createdAt": "2026-03-12T00:00:00Z",
        "updatedAt": "2026-03-12T00:00:01Z",
        "closeReason": None,
        "dataConsumed": 0,
        "proxyDataConsumed": 0,
        "usageType": "sandbox",
        "jobId": None,
        "launchState": None,
        "creditsUsed": 0,
        "region": "us-central",
        "sessionUrl": "https://example.com/session",
        "duration": 0,
        "proxyBytesUsed": 0,
        "vcpus": 2,
        "memMiB": 2048,
        "diskSizeMiB": 8192,
        "timeoutMinutes": 60,
        "expiresAt": 1_700_003_600_000,
        "idleTimeoutMinutes": 15,
        "onTimeout": "pause",
        "pausedSnapshotId": None,
        "runtime": {
            "transport": "regional_proxy",
            "host": "https://runtime.example.com",
            "baseUrl": "https://runtime.example.com/sandbox/sbx_123",
        },
        "exposedPorts": [],
        "token": "runtime-token",
        "tokenExpiresAt": "2026-03-12T12:00:00Z",
    }
    base.update(overrides)
    return base


def _make_sync_manager(responses):
    client = MagicMock()
    manager = SyncSandboxManager(client)
    calls = []

    def fake_request(method, path, data=None, params=None):
        calls.append((method, path, data))
        return responses.pop(0)

    manager._request = fake_request
    return manager, calls


def _make_async_manager(responses):
    client = MagicMock()
    manager = AsyncSandboxManager(client)
    calls = []

    async def fake_request(method, path, data=None, params=None):
        calls.append((method, path, data))
        return responses.pop(0)

    manager._request = AsyncMock(side_effect=fake_request)
    return manager, calls


def test_sync_sandbox_lifecycle_dict_and_model():
    responses = [
        _wire_detail(),
        {
            "success": True,
            "id": "sbx_123",
            "timeoutMinutes": 90,
            "expiresAt": 1_700_005_400_000,
            "idleTimeoutMinutes": 15,
            "lastActivityAt": 1_700_000_100_000,
        },
        {
            "success": True,
            "id": "sbx_123",
            "timeoutMinutes": 120,
            "expiresAt": 1_700_007_200_000,
            "idleTimeoutMinutes": 15,
            "lastActivityAt": 1_700_000_200_000,
        },
        {
            "success": True,
            "id": "sbx_123",
            "timeoutMinutes": 120,
            "expiresAt": 1_700_007_200_000,
            "idleTimeoutMinutes": 30,
            "lastActivityAt": 1_700_000_250_000,
        },
        {
            "success": True,
            "id": "sbx_123",
            "lastActivityAt": 1_700_000_300_000,
            "idleTimeoutMinutes": 30,
            "idleExpiresAt": 1_700_002_100_000,
            "expiresAt": 1_700_007_200_000,
        },
        {
            "success": True,
            "id": "sbx_123",
            "snapshotId": "snap_abc",
            "snapshotName": "sandbox-pause-sbx_123",
            "status": "created",
        },
        _wire_detail(id="sbx_456", timeoutMinutes=120, idleTimeoutMinutes=30),
    ]
    manager, calls = _make_sync_manager(responses)

    sandbox = manager.create(
        CreateSandboxParams(
            image_name="node",
            timeout_minutes=60,
            idle_timeout_minutes=15,
            on_timeout="pause",
        )
    )
    assert sandbox.expires_at == 1_700_003_600_000
    assert sandbox.idle_timeout_minutes == 15
    assert sandbox.on_timeout == "pause"

    ext = sandbox.extend_timeout(30)
    assert ext.timeout_minutes == 90
    assert sandbox.expires_at == 1_700_005_400_000

    set_res = sandbox.set_timeout(120)
    assert set_res.timeout_minutes == 120

    idle_res = manager.update_timeout(
        "sbx_123", SandboxTimeoutUpdateParams(idle_timeout_minutes=30)
    )
    assert idle_res.idle_timeout_minutes == 30

    keepalive = sandbox.refresh_activity()
    assert keepalive.idle_expires_at == 1_700_002_100_000

    paused = sandbox.pause()
    assert paused.snapshot_id == "snap_abc"
    assert sandbox.paused_snapshot_id == "snap_abc"

    resumed = manager.resume(
        "sbx_123", SandboxResumeParams(timeout_minutes=120, idle_timeout_minutes=30)
    )
    assert resumed.id == "sbx_456"

    assert [(m, p) for m, p, _ in calls] == [
        ("POST", "/sandbox"),
        ("PATCH", "/sandbox/sbx_123/timeout"),
        ("PATCH", "/sandbox/sbx_123/timeout"),
        ("PATCH", "/sandbox/sbx_123/timeout"),
        ("POST", "/sandbox/sbx_123/keepalive"),
        ("POST", "/sandbox/sbx_123/pause"),
        ("POST", "/sandbox/sbx_123/resume"),
    ]
    assert calls[0][2]["idleTimeoutMinutes"] == 15
    assert calls[0][2]["onTimeout"] == "pause"
    assert calls[1][2] == {"durationMinutes": 30}
    assert calls[2][2] == {"timeoutMinutes": 120}
    assert calls[3][2] == {"idleTimeoutMinutes": 30}
    assert calls[4][2] == {}
    assert calls[5][2] == {}
    assert calls[6][2] == {"timeoutMinutes": 120, "idleTimeoutMinutes": 30}


def test_async_sandbox_lifecycle():
    async def _run():
        responses = [
            _wire_detail(),
            {
                "success": True,
                "id": "sbx_123",
                "timeoutMinutes": 90,
                "expiresAt": 1_700_005_400_000,
                "idleTimeoutMinutes": 15,
                "lastActivityAt": 1_700_000_100_000,
            },
            {
                "success": True,
                "id": "sbx_123",
                "lastActivityAt": 1_700_000_300_000,
                "idleTimeoutMinutes": 15,
                "idleExpiresAt": 1_700_001_200_000,
                "expiresAt": 1_700_005_400_000,
            },
            {
                "success": True,
                "id": "sbx_123",
                "snapshotId": "snap_abc",
                "snapshotName": "sandbox-pause-sbx_123",
                "status": "created",
            },
            _wire_detail(id="sbx_789"),
        ]
        manager, calls = _make_async_manager(responses)

        sandbox = await manager.create(
            {
                "image_name": "node",
                "timeout_minutes": 60,
                "idle_timeout_minutes": 15,
                "on_timeout": "pause",
            }
        )
        ext = await sandbox.extend_timeout(30)
        assert ext.timeout_minutes == 90

        keepalive = await sandbox.refresh_activity()
        assert keepalive.idle_expires_at == 1_700_001_200_000

        paused = await sandbox.pause()
        assert paused.snapshot_id == "snap_abc"

        resumed = await manager.resume("sbx_123", {"timeout_minutes": 90})
        assert resumed.id == "sbx_789"
        assert [(m, p) for m, p, _ in calls] == [
            ("POST", "/sandbox"),
            ("PATCH", "/sandbox/sbx_123/timeout"),
            ("POST", "/sandbox/sbx_123/keepalive"),
            ("POST", "/sandbox/sbx_123/pause"),
            ("POST", "/sandbox/sbx_123/resume"),
        ]
        assert calls[1][2] == {"durationMinutes": 30}
        assert calls[2][2] == {}
        assert calls[3][2] == {}
        assert calls[4][2] == {"timeoutMinutes": 90}

    asyncio.run(_run())
