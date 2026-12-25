from datetime import datetime
from typing import Literal, Optional, Union

from typing_extensions import TypedDict


class AuditLogListParams(TypedDict, total=False):
    """Filters for searching the audit log.

    ``start`` and ``end`` are ISO 8601 strings with an offset, or aware
    datetimes, at most 31 days apart. They default to the last 24 hours.
    ``action`` is an action such as ``api-keys.create``, or a group such as
    ``api-keys.*``.
    """

    start: Optional[Union[str, datetime]]
    end: Optional[Union[str, datetime]]
    include_reads: Optional[bool]
    auth_method: Optional[
        Literal[
            "api_key",
            "dashboard_session",
            "cli_oauth",
            "mcp_oauth",
            "session_token",
            "none",
        ]
    ]
    api_key_id: Optional[str]
    action: Optional[str]
    outcome: Optional[Literal["success", "denied", "error"]]
    search: Optional[str]
    limit: Optional[int]
    cursor: Optional[str]


__all__ = ["AuditLogListParams"]
