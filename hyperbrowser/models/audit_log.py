from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
)


class AuditLogBaseModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class AuditLogListParams(AuditLogBaseModel):
    start: Optional[AwareDatetime] = None
    end: Optional[AwareDatetime] = None
    include_reads: Optional[bool] = Field(default=None, alias="includeReads")
    auth_method: Optional[
        Literal[
            "api_key",
            "dashboard_session",
            "cli_oauth",
            "mcp_oauth",
            "session_token",
            "none",
        ]
    ] = Field(default=None, alias="authMethod")
    api_key_id: Optional[str] = Field(default=None, alias="apiKeyId")
    action: Optional[str] = None
    outcome: Optional[Literal["success", "denied", "error"]] = None
    search: Optional[str] = None
    limit: Optional[int] = Field(default=None, ge=1, le=100)
    cursor: Optional[str] = None

    @field_serializer("start", "end")
    def _serialize_time(self, value: Optional[datetime]) -> Optional[str]:
        return value.isoformat() if value is not None else None


class AuditLogActor(AuditLogBaseModel):
    user_id: Optional[str] = Field(default=None, alias="userId")
    email: Optional[str] = None
    api_key_id: Optional[str] = Field(default=None, alias="apiKeyId")
    api_key_identifier: Optional[str] = Field(default=None, alias="apiKeyIdentifier")
    """The start of the API key, to recognize it by."""
    oauth_client_id: Optional[str] = Field(default=None, alias="oauthClientId")


class AuditLogEvent(AuditLogBaseModel):
    event_id: str = Field(alias="eventId")
    timestamp: datetime
    team_id: str = Field(alias="teamId")
    auth_method: str = Field(alias="authMethod")
    actor: AuditLogActor
    action: str
    resource_id: Optional[str] = Field(default=None, alias="resourceId")
    method: str
    path: str
    status: int
    outcome: str
    denial_reason: Optional[str] = Field(default=None, alias="denialReason")
    client_ip: Optional[str] = Field(default=None, alias="clientIp")
    user_agent: Optional[str] = Field(default=None, alias="userAgent")
    request_id: Optional[str] = Field(default=None, alias="requestId")
    detail: Optional[Dict[str, Any]] = None


class AuditLogListResponse(AuditLogBaseModel):
    events: List[AuditLogEvent] = Field(default_factory=list)
    next_cursor: Optional[str] = Field(default=None, alias="nextCursor")
    """``None`` on the last page."""
