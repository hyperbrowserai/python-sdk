"""Session telemetry: live events, stored logs, and the export destination."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ..types.telemetry import (
    HttpMethod,
    OtlpSignal,
    SessionConsoleLogLevel,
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
    before_seq: Optional[int] = Field(default=None, serialization_alias="beforeSeq")
    limit: Optional[int] = None
    order: Optional[SortOrder] = None


class SessionConsoleLogListParams(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    log_levels: Optional[List[SessionConsoleLogLevel]] = Field(
        default=None, serialization_alias="logLevels"
    )
    search: Optional[str] = None
    after_timestamp: Optional[int] = Field(
        default=None, serialization_alias="afterTimestamp"
    )
    before_timestamp: Optional[int] = Field(
        default=None, serialization_alias="beforeTimestamp"
    )
    order: Optional[SortOrder] = None
    limit: Optional[int] = None


class SessionNetworkCallListParams(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    methods: Optional[List[HttpMethod]] = None
    status_codes: Optional[List[str]] = Field(
        default=None, serialization_alias="statusCodes"
    )
    search: Optional[str] = None
    after_timestamp: Optional[int] = Field(
        default=None, serialization_alias="afterTimestamp"
    )
    before_timestamp: Optional[int] = Field(
        default=None, serialization_alias="beforeTimestamp"
    )
    order: Optional[SortOrder] = None
    limit: Optional[int] = None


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
    target_id: Optional[str] = Field(default=None, alias="targetId")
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
    """The next page's ``after_seq``, or its ``before_seq`` with
    ``order="desc"``."""
    has_more: bool = Field(alias="hasMore")
    oldest_seq: Optional[int] = Field(default=None, alias="oldestSeq")
    """The oldest event still kept, if any."""
    buffer_expired: bool = Field(alias="bufferExpired")
    """The session had events, and they are no longer kept."""


class SessionPageVisit(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    session_id: str = Field(alias="sessionId")
    team_id: str = Field(alias="teamId")
    url: str
    timestamp: int
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class SessionConsoleLog(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    session_id: str = Field(alias="sessionId")
    team_id: str = Field(alias="teamId")
    page_id: Optional[str] = Field(default=None, alias="pageId")
    log: str
    log_level: str = Field(alias="logLevel")
    timestamp: int
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class SessionConsoleLogListResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    console_logs: List[SessionConsoleLog] = Field(alias="consoleLogs")
    pages: List[SessionPageVisit]
    """Every page the session visited; ``page_id`` refers to these."""


class SessionNetworkCall(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    session_id: str = Field(alias="sessionId")
    team_id: str = Field(alias="teamId")
    page_id: Optional[str] = Field(default=None, alias="pageId")
    url: str
    method: str
    status_code: int = Field(alias="statusCode")
    timing: Any = None
    timestamp: int
    request_body_size: Optional[int] = Field(default=None, alias="requestBodySize")
    response_body_size: Optional[int] = Field(default=None, alias="responseBodySize")
    request_content_type: Optional[str] = Field(
        default=None, alias="requestContentType"
    )
    response_content_type: Optional[str] = Field(
        default=None, alias="responseContentType"
    )
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class SessionNetworkCallListResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    network_calls: List[SessionNetworkCall] = Field(alias="networkCalls")
    pages: List[SessionPageVisit]
    """Every page the session visited; ``page_id`` refers to these."""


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
