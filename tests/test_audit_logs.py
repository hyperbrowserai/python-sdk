"""Searching and downloading the audit log."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from hyperbrowser.models import AuditLogListParams
from tests.test_credentials import mock_clients, respond

PERIOD = {
    "start": "2026-12-01T00:00:00Z",
    "end": datetime(2026, 12, 2, tzinfo=timezone(timedelta(hours=2))),
}
EVENT = {
    "eventId": "e1",
    "timestamp": "2026-12-25T10:00:00.000Z",
    "teamId": "t1",
    "actor": {"apiKeyId": "k1", "apiKeyIdentifier": "hb_1"},
    "authMethod": "api_key",
    "action": "api-keys.create",
    "method": "POST",
    "path": "/api/api-key",
    "status": 403,
    "outcome": "denied",
    "denialReason": "scope",
    "resourceId": None,
    "detail": {"settings": ["name"]},
    "addedLater": True,
}


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def sdk(request):
    yield from mock_clients(request.param)


def test_list_sends_filters_and_parses_events(sdk):
    client, call, calls, outcomes = sdk
    respond(outcomes, {"events": [EVENT], "nextCursor": "next"})
    page = call(
        client.audit_logs.list,
        dict(PERIOD, include_reads=True, api_key_id="k1", action="api-keys.*"),
    )
    assert calls[0].url.path == "/api/audit-logs"
    assert dict(calls[0].url.params) == {
        "start": "2026-12-01T00:00:00+00:00",
        "end": "2026-12-02T00:00:00+02:00",
        "includeReads": "true",
        "apiKeyId": "k1",
        "action": "api-keys.*",
    }
    assert page.next_cursor == "next"
    event = page.events[0]
    assert (event.event_id, event.actor.api_key_identifier) == ("e1", "hb_1")
    assert event.resource_id is None
    assert event.detail == {"settings": ["name"]}


def test_list_needs_no_params(sdk):
    client, call, calls, outcomes = sdk
    respond(outcomes, {"events": [], "nextCursor": None})
    assert call(client.audit_logs.list).events == []
    assert dict(calls[0].url.params) == {}


def test_a_time_without_an_offset_is_refused():
    with pytest.raises(ValidationError):
        AuditLogListParams(start=datetime(2026, 12, 1))
