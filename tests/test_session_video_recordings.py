import asyncio
import json
import time

import httpx
import pytest
from pydantic import ValidationError

from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import (
    AddVideoRecordingMarkerParams,
    SessionDetail,
    StartVideoRecordingParams,
)

BASE = "/api/session/a%2Fb/video-recordings"
RECORDING = {
    "id": "rec",
    "sessionId": "a/b",
    "name": "checkout",
    "scope": "on_demand",
    "status": "recording",
    "frameRate": 10,
    "maxDurationSeconds": None,
    "startedAt": "2026-12-25T00:00:00.000Z",
    "stoppedAt": None,
    "stopReason": None,
    "durationMs": None,
    "sizeBytes": None,
    "recordingUrl": None,
    "error": None,
    "errorCode": None,
    "markers": [],
}
MARKER = {
    "id": "m",
    "name": "Paid",
    "offsetMs": 1200,
    "createdAt": "2026-12-25T00:00:01.200Z",
}


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def sdk(request, monkeypatch):
    """Exercise the same wire contract through both public clients and transports."""
    is_async = request.param
    loop = asyncio.new_event_loop()
    client = (AsyncHyperbrowser if is_async else Hyperbrowser)(api_key="test-key")
    calls = []
    outcomes = []

    def handler(req):
        calls.append(req)
        status, body = outcomes.pop(0)
        if isinstance(body, bytes):
            return httpx.Response(status, content=body)
        return httpx.Response(status, json=body)

    def call(method, *args, **kwargs):
        result = method(*args, **kwargs)
        return loop.run_until_complete(result) if is_async else result

    for name in ("sync", "async_transport"):
        monkeypatch.setattr(
            f"hyperbrowser.transport.{name}.get_retry_delay_seconds", lambda _: 0
        )
    call(client.transport.close)
    client.transport.client = (httpx.AsyncClient if is_async else httpx.Client)(
        transport=httpx.MockTransport(handler)
    )
    if is_async:
        client.transport._closed = False
    yield client.sessions.video_recordings, call, calls, outcomes
    call(client.close)
    loop.close()


def sent(request):
    return (
        request.method,
        request.url.raw_path.decode(),
        json.loads(request.content) if request.content else None,
    )


def test_start_sends_only_what_was_given(sdk):
    recordings, call, calls, outcomes = sdk
    outcomes += [(201, RECORDING)] * 3
    assert call(recordings.start, "a/b").status == "recording"
    params = {
        "name": "checkout",
        "frame_rate": 5,
        "mark_agent_steps": False,
        "record_audio": True,
    }
    call(recordings.start, "a/b", params)
    call(recordings.start, "a/b", StartVideoRecordingParams(**params))
    body = {
        "name": "checkout",
        "frameRate": 5,
        "markAgentSteps": False,
        "recordAudio": True,
    }
    assert [sent(request) for request in calls] == [
        ("POST", BASE, {}),
        ("POST", BASE, body),
        ("POST", BASE, body),
    ]


def test_stop_get_list_mark_and_delete(sdk):
    recordings, call, calls, outcomes = sdk
    outcomes += [
        (200, {**RECORDING, "status": "processing", "stopReason": "requested"}),
        (200, {**RECORDING, "markers": [MARKER]}),
        (200, {"recordings": [RECORDING]}),
        (201, MARKER),
        (201, MARKER),
        (204, b""),
    ]
    assert call(recordings.stop, "a/b", "rec").stop_reason == "requested"
    assert call(recordings.get, "a/b", "rec").markers[0].offset_ms == 1200
    assert call(recordings.list, "a/b").recordings[0].id == "rec"
    assert call(recordings.add_marker, "a/b", "rec", {"name": "Paid"}).id == "m"
    call(recordings.add_marker, "a/b", "rec", AddVideoRecordingMarkerParams(name="P"))
    assert call(recordings.delete, "a/b", "rec") is None
    assert [sent(request) for request in calls] == [
        ("POST", f"{BASE}/rec/stop", {}),
        ("GET", f"{BASE}/rec", None),
        ("GET", BASE, None),
        ("POST", f"{BASE}/rec/markers", {"name": "Paid"}),
        ("POST", f"{BASE}/rec/markers", {"name": "P"}),
        ("DELETE", f"{BASE}/rec", None),
    ]
    with pytest.raises(ValidationError):
        call(recordings.add_marker, "a/b", "rec", {})


def test_download_returns_the_bytes_and_retries_like_any_other_read(sdk):
    recordings, call, calls, outcomes = sdk
    outcomes += [(503, {"message": "busy"}), (200, b"\x00\xff\x80\n\r")]
    assert call(recordings.download, "a/b", "rec") == b"\x00\xff\x80\n\r"
    assert [request.url.raw_path.decode() for request in calls] == [
        f"{BASE}/rec/download"
    ] * 2


def test_errors_keep_the_api_code_and_a_start_is_never_repeated(sdk):
    recordings, call, calls, outcomes = sdk
    outcomes += [
        (409, {"message": "Two are running", "code": "recording_limit_reached"}),
        (503, {"message": "Try again", "code": "recording_unavailable"}),
        (409, {"message": "Not saved yet", "code": "recording_not_ready"}),
    ]
    for method, args, status, code in [
        (recordings.start, ("a/b",), 409, "recording_limit_reached"),
        (recordings.start, ("a/b",), 503, "recording_unavailable"),
        (recordings.download, ("a/b", "rec"), 409, "recording_not_ready"),
    ]:
        with pytest.raises(HyperbrowserError) as error:
            call(method, *args)
        assert (error.value.status_code, error.value.code) == (status, code)
    assert len(calls) == 3


def test_wait_until_complete(sdk):
    recordings, call, calls, outcomes = sdk
    outcomes += [
        (200, RECORDING),
        (200, {**RECORDING, "status": "completed", "recordingUrl": "https://a.test"}),
        (200, {**RECORDING, "status": "failed", "errorCode": "no_video"}),
        (200, RECORDING),
    ]
    saved = call(
        recordings.wait_until_complete, "a/b", "rec", poll_interval_seconds=0.01
    )
    assert saved.recording_url == "https://a.test"
    assert call(recordings.wait_until_complete, "a/b", "rec").error_code == "no_video"
    with pytest.raises(HyperbrowserError, match=r"status: recording"):
        call(recordings.wait_until_complete, "a/b", "rec", timeout_seconds=0)
    assert len(calls) == 4


def test_a_slow_poll_does_not_outlast_the_wait(sdk):
    recordings, call, calls, _ = sdk

    def slow(request):
        calls.append(request)
        time.sleep(0.02)
        raise httpx.ReadTimeout("slow", request=request)

    recordings._client.transport.client._transport.handler = slow
    with pytest.raises(HyperbrowserError, match=r"not saved within 0.01 seconds"):
        call(recordings.wait_until_complete, "a/b", "rec", timeout_seconds=0.01)
    assert {request.extensions["timeout"]["read"] for request in calls} == {1}

    recordings._client.transport.client._transport.handler = lambda _: httpx.Response(
        404, json={"message": "Recording not found"}
    )
    with pytest.raises(HyperbrowserError, match="Recording not found"):
        call(recordings.wait_until_complete, "a/b", "rec", timeout_seconds=0)


def test_a_session_names_its_own_recording():
    assert SessionDetail.model_fields["video_recording_id"].alias == "videoRecordingId"
    assert not SessionDetail.model_fields["video_recording_id"].is_required()
