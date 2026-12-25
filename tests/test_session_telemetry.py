import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

import hyperbrowser.telemetry_common as telemetry_common
from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import (
    CreateSessionParams,
    SessionConsoleLogListParams,
    SessionNetworkCallListParams,
    SessionOtlpExportParams,
    SessionTelemetryListParams,
    SessionTelemetryStreamParams,
    SessionTraceContext,
    SetOtlpDestinationParams,
)

TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
DESTINATION = {
    "id": "d-1",
    "endpoint": "https://otel.example.com",
    "signals": ["logs", "traces"],
    "headerNames": ["x-api-key"],
    "lastExportAt": None,
    "consecutiveFailures": 0,
    "lastError": None,
    "lastErrorAt": None,
    "createdAt": "2026-12-01T00:00:00.000Z",
    "updatedAt": "2026-12-01T00:00:00.000Z",
}
PAGE = {
    "id": "p-1",
    "sessionId": "s-1",
    "teamId": "t-1",
    "url": "https://example.com",
    "timestamp": "1767000000000",
    "createdAt": "2026-12-01T00:00:00.000Z",
    "updatedAt": "2026-12-01T00:00:00.000Z",
}


class Body(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A streamed body in given pieces, optionally cut off by an error."""

    def __init__(self, *chunks, error=None):
        self.chunks = [c.encode() if isinstance(c, str) else c for c in chunks]
        self.error = error
        self.closed = False

    def __iter__(self):
        yield from self.chunks
        if self.error:
            raise self.error

    async def __aiter__(self):
        for chunk in self:
            yield chunk

    def close(self):
        self.closed = True

    async def aclose(self):
        self.closed = True


def frame(seq, text="hi"):
    event = {
        "type": "console_log",
        "category": "console",
        "timestamp": 1767000000000,
        "sessionId": "s-1",
        "pageId": "p-1",
        "targetId": None,
        "truncated": False,
        "data": {"level": "log", "text": text},
    }
    body = json.dumps({"seq": seq, "event": event}, ensure_ascii=False)
    return f"id: {seq}\ndata: {body}\n\n"


def streamed(*chunks, error=None):
    return httpx.Response(200, stream=Body(*chunks, error=error))


OPENING = "retry: 3000\nid: 5\n\n"


def over():
    return httpx.Response(204)


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def sdk(request, monkeypatch):
    """The same wire contract through both public clients and transports."""
    monkeypatch.setattr(telemetry_common, "RETRY_MIN_SECONDS", 0.0)
    is_async = request.param
    loop = asyncio.new_event_loop()
    client = (AsyncHyperbrowser if is_async else Hyperbrowser)(api_key="test-key")
    calls = []
    outcomes = []

    def handler(req):
        calls.append(req)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def call(method, *args):
        result = method(*args)
        return loop.run_until_complete(result) if is_async else result

    def follow(params=None, seen=None):
        """Every event of the stream; ``seen`` keeps those before an error."""
        seen = [] if seen is None else seen

        async def collect():
            async for item in client.sessions.telemetry.stream("s-1", params):
                seen.append(item)

        if is_async:
            loop.run_until_complete(collect())
        else:
            seen.extend(client.sessions.telemetry.stream("s-1", params))
        return seen

    call(client.transport.close)
    client.transport.client = (httpx.AsyncClient if is_async else httpx.Client)(
        transport=httpx.MockTransport(handler),
        headers={"x-api-key": "test-key"},
        timeout=30,
    )
    if is_async:
        client.transport._closed = False
    client.is_async = is_async
    yield client, call, follow, calls, outcomes
    call(client.close)
    loop.close()


def query(request):
    return request.url.params.multi_items()


def test_stream_resumes_after_a_dropped_connection(sdk):
    _, _, follow, calls, outcomes = sdk
    cut = frame(8)[:-10]
    outcomes += [
        streamed(OPENING, frame(6), frame(7) + cut, error=httpx.ReadError("reset")),
        httpx.ConnectError("refused"),
        httpx.Response(503, json={"message": "restarting"}),
        streamed("id: 7\n\n", frame(8)),
        over(),
    ]

    events = follow({"types": ["console_log"], "categories": ["console", "page"]})

    assert [item.seq for item in events] == [6, 7, 8]
    assert events[0].event.data == {"level": "log", "text": "hi"}
    assert events[0].event.session_id == "s-1"
    filters = [
        ("types", "console_log"),
        ("categories", "console"),
        ("categories", "page"),
    ]
    assert query(calls[0]) == filters
    assert [query(c) for c in calls[1:]] == [
        filters + [("lastEventId", "7")],
        filters + [("lastEventId", "7")],
        filters + [("lastEventId", "7")],
        filters + [("lastEventId", "8")],
    ]
    assert calls[0].url.path == "/api/session/s-1/telemetry/stream"
    assert calls[0].headers["x-api-key"] == "test-key"


def test_stream_moves_on_with_frames_that_carry_no_event(sdk):
    _, _, follow, calls, outcomes = sdk
    outcomes += [streamed(OPENING, ": ping\n\n", "id: 40\n\n"), over()]

    assert follow({"replay": "all"}) == []

    assert query(calls[0]) == [("replay", "all")]
    # Once the position is known, replaying would repeat events.
    assert query(calls[1]) == [("lastEventId", "40")]


def test_stream_survives_any_split_and_unicode_line_separators(sdk):
    _, _, follow, _, outcomes = sdk
    text = "a\u2028b\x85c é"
    raw = (OPENING + frame(6, text)).replace("\n", "\r\n").encode()
    outcomes += [streamed(*[raw[i : i + 1] for i in range(len(raw))]), over()]

    (item,) = follow(SessionTelemetryStreamParams(last_event_id=5))

    assert item.event.data["text"] == text


def test_stream_reports_a_refusal(sdk):
    _, _, follow, calls, outcomes = sdk
    outcomes.append(httpx.Response(409, json={"message": "not enabled"}))
    with pytest.raises(HyperbrowserError, match="not enabled") as refused:
        follow()
    assert refused.value.status_code == 409

    # The first connection is not retried, and neither is a later refusal.
    outcomes.append(httpx.ConnectError("refused"))
    with pytest.raises(HyperbrowserError):
        follow()
    assert len(calls) == 2
    outcomes += [
        streamed(OPENING, frame(6)),
        httpx.Response(401, json={"message": "key revoked"}),
    ]
    seen = []
    with pytest.raises(HyperbrowserError, match="key revoked"):
        follow(None, seen)
    assert len(calls) == 4


def test_an_event_that_cannot_be_parsed_is_not_retried(sdk):
    _, _, follow, calls, outcomes = sdk
    for data in ("{", "{}", "[]", "1"):
        calls.clear()
        outcomes.append(streamed(f"id: 6\ndata: {data}\n\n"))
        with pytest.raises(HyperbrowserError):
            follow({"last_event_id": 5})
        assert len(calls) == 1


def test_stream_gives_up_after_ten_failures_in_a_row(sdk):
    _, _, follow, calls, outcomes = sdk
    outcomes += [streamed(OPENING)]
    outcomes += [httpx.Response(429, json={"message": "too many"}) for _ in range(11)]
    with pytest.raises(HyperbrowserError, match="too many"):
        follow()
    assert len(calls) == 11


def test_a_connection_dropped_at_once_is_resumed_and_starts_the_count_over(sdk):
    _, _, follow, calls, outcomes = sdk
    dropped = httpx.ReadError("dropped")
    outcomes += [streamed(": ping\n\n", error=dropped), streamed(frame(6)), over()]
    assert [item.seq for item in follow({"last_event_id": 5})] == [6]
    assert [query(c) for c in calls] == [
        [("lastEventId", seq)] for seq in ("5", "5", "6")
    ]

    # There is no position to resume from yet.
    calls.clear()
    outcomes.append(streamed(": ping\n\n"))
    with pytest.raises(HyperbrowserError, match="before it started"):
        follow()
    assert len(calls) == 1

    calls.clear()
    for _ in range(2):
        outcomes.append(streamed(OPENING, error=dropped))
        outcomes += [httpx.Response(503, json={"message": "busy"}) for _ in range(9)]
    outcomes.append(over())
    assert follow({"last_event_id": 5}) == []
    assert len(calls) == 21


def test_the_wait_doubles_when_connections_are_dropped_at_once(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(telemetry_common.time, "monotonic", lambda: now[0])
    state = telemetry_common.TelemetryStreamState({"last_event_id": 5})

    def lasted(seconds):
        state.opened()
        now[0] += seconds
        return state.next_delay(None)

    assert [lasted(0) for _ in range(7)] == [1, 2, 4, 8, 16, 30, 30]
    assert [lasted(3600), lasted(3600), lasted(0)] == [1, 1, 2]


def test_stream_without_reconnecting(sdk):
    _, _, follow, calls, outcomes = sdk
    outcomes.append(streamed(OPENING, frame(6)))
    assert [item.seq for item in follow({"reconnect": False})] == [6]
    outcomes.append(streamed(OPENING, frame(6), error=httpx.ReadError("reset")))
    with pytest.raises(HyperbrowserError):
        follow({"reconnect": False})
    assert len(calls) == 2
    assert query(calls[0]) == []


def test_leaving_the_stream_closes_the_connection(sdk):
    client, call, _, calls, outcomes = sdk
    body = Body(OPENING, frame(6), frame(7))
    outcomes.append(httpx.Response(200, stream=body))
    events = client.sessions.telemetry.stream("s-1")
    if client.is_async:
        assert call(events.__anext__).seq == 6
        call(events.aclose)
    else:
        assert next(events).seq == 6
        events.close()
    assert body.closed
    assert len(calls) == 1


def test_stream_rejects_unknown_params_before_calling(sdk):
    _, _, follow, calls, _ = sdk
    with pytest.raises(ValidationError):
        follow({"lastEventId": 3})
    assert calls == []


def test_recent_events(sdk):
    client, call, _, calls, outcomes = sdk
    envelope = json.loads(frame(6).split("data: ")[1])
    outcomes.append(
        httpx.Response(
            200,
            json={
                "events": [envelope],
                "nextSeq": 6,
                "hasMore": True,
                "oldestSeq": 2,
                "bufferExpired": False,
            },
        )
    )
    page = call(
        client.sessions.telemetry.list,
        "s/1",
        {"after_seq": 0, "before_seq": 9, "limit": 1, "order": "desc"},
    )
    assert calls[0].url.raw_path.startswith(b"/api/session/s%2F1/telemetry/events?")
    assert query(calls[0]) == [
        ("afterSeq", "0"),
        ("beforeSeq", "9"),
        ("limit", "1"),
        ("order", "desc"),
    ]
    assert page.events[0].seq == 6
    assert (page.next_seq, page.has_more, page.oldest_seq) == (6, True, 2)
    assert page.buffer_expired is False


def test_stored_console_logs_and_network_calls(sdk):
    client, call, _, calls, outcomes = sdk
    record = {k: v for k, v in PAGE.items() if k != "url"}
    log = {**record, "pageId": "p-1", "log": "boom", "logLevel": "error"}
    network_call = {
        **PAGE,
        "pageId": None,
        "method": "GET",
        "statusCode": 404,
        "timing": None,
        "requestBodySize": None,
        "responseBodySize": "12",
        "requestContentType": None,
        "responseContentType": "text/html",
    }
    outcomes += [
        httpx.Response(200, json={"consoleLogs": [log], "pages": [PAGE]}),
        httpx.Response(200, json={"networkCalls": [network_call], "pages": [PAGE]}),
    ]
    logs = call(
        client.sessions.console_logs.list,
        "s-1",
        {"log_levels": ["error", "warning"], "after_timestamp": 5},
    )
    network = call(
        client.sessions.network_calls.list,
        "s-1",
        {"status_codes": ["4xx"], "methods": ["GET"], "search": "a b"},
    )
    assert calls[0].url.path == "/api/session/s-1/console"
    assert query(calls[0]) == [
        ("logLevels", "error"),
        ("logLevels", "warning"),
        ("afterTimestamp", "5"),
    ]
    assert calls[1].url.path == "/api/session/s-1/network"
    assert query(calls[1]) == [
        ("methods", "GET"),
        ("statusCodes", "4xx"),
        ("search", "a b"),
    ]
    assert logs.console_logs[0].log_level == "error"
    assert logs.console_logs[0].timestamp == 1767000000000
    assert logs.pages[0].url == "https://example.com"
    assert network.network_calls[0].response_body_size == 12


def test_export_destination(sdk):
    client, call, _, calls, outcomes = sdk
    failed = {
        "success": False,
        "results": [
            {"signal": "logs", "success": True, "statusCode": 200},
            {"signal": "traces", "success": False, "error": "timed out"},
        ],
    }
    outcomes += [
        httpx.Response(200, json={"destination": None}),
        httpx.Response(200, json={"destination": DESTINATION}),
        httpx.Response(200, json=failed),
        httpx.Response(200, json={"deleted": True}),
    ]
    destination = client.telemetry.destination
    assert call(destination.get).destination is None
    saved = call(
        destination.set,
        {
            "endpoint": "https://otel.example.com",
            "signals": ["logs"],
            "headers": {"X-Api-Key": "secret"},
        },
    )
    result = call(destination.test)
    assert call(destination.delete).deleted is True

    assert [(c.method, c.url.path) for c in calls] == [
        ("GET", "/api/telemetry/destination"),
        ("PUT", "/api/telemetry/destination"),
        ("POST", "/api/telemetry/destination/test"),
        ("DELETE", "/api/telemetry/destination"),
    ]
    assert json.loads(calls[1].content) == {
        "endpoint": "https://otel.example.com",
        "signals": ["logs"],
        "headers": {"X-Api-Key": "secret"},
    }
    assert saved.destination.header_names == ["x-api-key"]
    assert result.success is False
    assert result.results[1].error == "timed out"


def test_pydantic_requests(sdk):
    client, call, _, calls, outcomes = sdk
    empty = {"events": [], "nextSeq": 0, "hasMore": False, "oldestSeq": None}
    outcomes += [
        httpx.Response(200, json={**empty, "bufferExpired": False}),
        httpx.Response(200, json={"consoleLogs": [], "pages": []}),
        httpx.Response(200, json={"networkCalls": [], "pages": []}),
        httpx.Response(200, json={"destination": DESTINATION}),
    ]
    sessions = client.sessions
    call(sessions.telemetry.list, "s-1", SessionTelemetryListParams(after_seq=3))
    call(
        sessions.console_logs.list,
        "s-1",
        SessionConsoleLogListParams(log_levels=["error"]),
    )
    call(
        sessions.network_calls.list,
        "s-1",
        SessionNetworkCallListParams(status_codes=["4xx"]),
    )
    call(
        client.telemetry.destination.set,
        SetOtlpDestinationParams(endpoint="https://otel.example.com", headers={}),
    )
    assert [query(c) for c in calls] == [
        [("afterSeq", "3")],
        [("logLevels", "error")],
        [("statusCodes", "4xx")],
        [],
    ]
    assert json.loads(calls[3].content) == {
        "endpoint": "https://otel.example.com",
        "headers": {},
    }


def test_header_values_stay_out_of_the_repr():
    params = SetOtlpDestinationParams(
        endpoint="https://otel.example.com", headers={"x-api-key": "secret"}
    )
    assert "secret" not in repr(params)


def test_session_options(sdk):
    client, call, _, calls, outcomes = sdk
    for params in [
        {},
        {
            "telemetry_stream": True,
            "otlp_export": {"enabled": False},
            "trace_context": {"traceparent": TRACEPARENT},
        },
        CreateSessionParams(
            telemetry_stream=True,
            otlp_export=SessionOtlpExportParams(enabled=False),
            trace_context=SessionTraceContext(traceparent=TRACEPARENT),
        ),
    ]:
        outcomes.append(httpx.Response(400, json={"message": "stop before parsing"}))
        with pytest.raises(HyperbrowserError):
            call(client.sessions.create, params)
    sent = [json.loads(c.content) for c in calls]
    assert not {"telemetryStream", "otlpExport", "traceContext"} & set(sent[0])
    for body in sent[1:]:
        assert body["telemetryStream"] is True
        assert body["otlpExport"] == {"enabled": False}
        assert body["traceContext"] == {"traceparent": TRACEPARENT}
