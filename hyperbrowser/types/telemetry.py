"""Typed dictionary requests for session telemetry and its export."""

from typing import Dict, List, Literal, Optional, Union

from typing_extensions import Required, TypedDict

SessionTelemetryCategory = Union[
    Literal[
        "console",
        "network",
        "page",
        "captcha",
        "download",
        "credential",
        "agent",
        "session",
    ],
    str,
]
SessionTelemetryEventType = Union[
    Literal[
        "console_log",
        "console_error",
        "network_response",
        "page_navigation",
        "page_tab_opened",
        "captcha_detected",
        "captcha_solved",
        "captcha_error",
        "file_downloaded",
        "downloads_archive_completed",
        "downloads_archive_failed",
        "credential_filled",
        "credential_fill_refused",
        "agent_step",
        "agent_task_finished",
        "session_closed",
    ],
    str,
]
SessionConsoleLogLevel = Literal["log", "debug", "info", "error", "warning"]
HttpMethod = Literal["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"]
OtlpSignal = Literal["logs", "traces"]
SortOrder = Literal["asc", "desc"]


class SessionTelemetryStreamParams(TypedDict, total=False):
    """Which events to follow and where to start.

    Starts at new events; ``last_event_id`` resumes after the event with that
    ``seq`` and ``replay="all"`` starts at the oldest event still kept.
    ``reconnect=False`` turns off resuming after a dropped connection.
    """

    types: Optional[List[SessionTelemetryEventType]]
    categories: Optional[List[SessionTelemetryCategory]]
    last_event_id: Optional[int]
    replay: Optional[Literal["all"]]
    reconnect: bool


class SessionTelemetryListParams(TypedDict, total=False):
    """Filters and paging for recent events; ``limit`` is 1-500 (default 100)."""

    types: Optional[List[SessionTelemetryEventType]]
    categories: Optional[List[SessionTelemetryCategory]]
    after_seq: Optional[int]
    before_seq: Optional[int]
    limit: Optional[int]
    order: Optional[SortOrder]


class SessionConsoleLogListParams(TypedDict, total=False):
    """Filters for console logs; ``limit`` is 1-10,000 (default 1,000)."""

    log_levels: Optional[List[SessionConsoleLogLevel]]
    search: Optional[str]
    after_timestamp: Optional[int]
    before_timestamp: Optional[int]
    order: Optional[SortOrder]
    limit: Optional[int]


class SessionNetworkCallListParams(TypedDict, total=False):
    """Filters for network calls; ``limit`` is 1-10,000 (default 1,000).

    ``status_codes`` takes exact codes such as "404", or "2xx" to "5xx".
    """

    methods: Optional[List[HttpMethod]]
    status_codes: Optional[List[str]]
    search: Optional[str]
    after_timestamp: Optional[int]
    before_timestamp: Optional[int]
    order: Optional[SortOrder]
    limit: Optional[int]


class SetOtlpDestinationParams(TypedDict, total=False):
    """The team's OTLP/HTTP receiver.

    ``endpoint`` is the base URL, without ``/v1/logs`` or ``/v1/traces``.
    ``headers`` replaces all stored headers; leave it out to keep them, which
    is only allowed while the endpoint stays on the same host.
    """

    endpoint: Required[str]
    signals: Optional[List[OtlpSignal]]
    headers: Optional[Dict[str, str]]


__all__ = [
    "SessionConsoleLogListParams",
    "SessionNetworkCallListParams",
    "SessionTelemetryListParams",
    "SessionTelemetryStreamParams",
    "SetOtlpDestinationParams",
]
