"""Typed dictionary requests for code run next to a session's browser."""

from typing_extensions import Required, TypedDict


class PlaywrightExecuteParams(TypedDict, total=False):
    """Playwright code; timeout_seconds is 1–120 (default 60)."""

    code: Required[str]
    executor: str
    target_id: str
    timeout_seconds: int


class ReplExecuteParams(TypedDict, total=False):
    """REPL code; timeout_seconds is 1–120 (default 60)."""

    code: Required[str]
    reset: bool
    target_id: str
    timeout_seconds: int
