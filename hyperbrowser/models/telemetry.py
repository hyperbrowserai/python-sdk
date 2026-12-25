"""Session telemetry: live events and the export destination."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ..types.telemetry import (
    OtlpSignal,
    SessionTelemetryCategory,
    SessionTelemetryEventType,
    SortOrder,
)


class SessionTelemetryStreamParams(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    types: Optional[List[SessionTelemetryEventType]] = None
    categories: Optional[List[SessionTelemetryCategory]] = None
    last_event_id: Optional[int] = Field(
        default=None, ge=0, serialization_alias="lastEventId"
    )
    replay: Optional[Literal["all"]] = None
    reconnect: bool = Field(default=True, exclude=True)


class SessionTelemetryListParams(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    types: Optional[List[SessionTelemetryEventType]] = None
    categories: Optional[List[SessionTelemetryCategory]] = None
    after_seq: Optional[int] = Field(default=None, serialization_alias="afterSeq")
    limit: Optional[int] = None
    order: Optional[SortOrder] = None


class SetOtlpDestinationParams(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    endpoint: str
    signals: Optional[List[OtlpSignal]] = None
    # Usually a credential, so kept out of the repr.
    headers: Optional[Dict[str, str]] = Field(default=None, repr=False)


class SessionTelemetryEvent(BaseModel):
    """Something that happened in a session.

    ``data`` depends on ``type`` and keeps the API's key names: ``text`` and
    ``level`` for console events, ``url``, ``method`` and ``statusCode`` for
    network responses, and so on. Console text and URLs are written by the
    pages the browser visits. An event over 16 KB is cut to fit, which sets
    ``truncated`` and can leave fields out of ``data``.
    """

    model_config = ConfigDict(populate_by_name=True)

    type: str
    category: str
    timestamp: int
    """Unix milliseconds."""
    session_id: str = Field(alias="sessionId")
    page_id: Optional[str] = Field(default=None, alias="pageId")
    """The tab's CDP target ID, on tab, CAPTCHA and credential events."""
    truncated: bool = False
    data: Dict[str, Any] = Field(default_factory=dict)


class SessionTelemetryEnvelope(BaseModel):
    seq: int
    """The event's place in the session; resume after it with
    ``last_event_id``."""
    event: SessionTelemetryEvent


class SessionTelemetryListResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    events: List[SessionTelemetryEnvelope]
    next_seq: int = Field(alias="nextSeq")
    """Pass it as ``after_seq`` to read what came after this page."""
    has_more: bool = Field(alias="hasMore")
    oldest_seq: Optional[int] = Field(default=None, alias="oldestSeq")
    """The oldest event still kept, if any."""
    buffer_expired: bool = Field(alias="bufferExpired")
    """The session had events, and they are no longer kept."""


class OtlpDestination(BaseModel):
    """Where the team's session telemetry is exported. Header values are never
    returned."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    endpoint: str
    signals: List[str]
    header_names: List[str] = Field(alias="headerNames")
    last_export_at: Optional[datetime] = Field(default=None, alias="lastExportAt")
    consecutive_failures: int = Field(alias="consecutiveFailures")
    last_error: Optional[str] = Field(default=None, alias="lastError")
    last_error_at: Optional[datetime] = Field(default=None, alias="lastErrorAt")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class OtlpDestinationResponse(BaseModel):
    destination: Optional[OtlpDestination] = None


class OtlpDestinationDeleteResult(BaseModel):
    deleted: bool


class OtlpDestinationSignalResult(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    signal: str
    success: bool
    status_code: Optional[int] = Field(default=None, alias="statusCode")
    error: Optional[str] = None


class OtlpDestinationTestResult(BaseModel):
    success: bool
    error: Optional[str] = None
    """Set when the test could not be run at all."""
    results: List[OtlpDestinationSignalResult] = Field(default_factory=list)
