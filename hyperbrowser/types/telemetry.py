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
        "credential_filled",
        "credential_fill_refused",
        "agent_step",
        "agent_task_finished",
        "session_closed",
    ],
    str,
]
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
    limit: Optional[int]
    order: Optional[SortOrder]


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
    "SessionTelemetryListParams",
    "SessionTelemetryStreamParams",
    "SetOtlpDestinationParams",
]
