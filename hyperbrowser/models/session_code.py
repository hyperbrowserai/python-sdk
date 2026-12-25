"""Requests and responses for code run next to a session's browser."""

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class PlaywrightExecuteParams(BaseModel):
    """
    code: JavaScript or TypeScript run as the body of an async function.
    ``page``, ``context`` and ``browser`` are Playwright objects for the
    session's browser, and what it returns becomes ``result``. Calls
    run one after another.

    target_id: Tab to run in, by default the one in front. Needed when several
    tabs are open and it is not certain which one that is, which is an error that
    lists them. While your own Playwright is connected and several tabs are
    open, that is every call.
    """

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    code: str = Field(min_length=1)
    target_id: Optional[str] = Field(default=None, serialization_alias="targetId")
    timeout_seconds: int = Field(
        default=60, ge=1, le=120, strict=True, serialization_alias="timeoutSeconds"
    )


class SessionCodeError(BaseModel):
    """What the code threw, or why it was stopped."""

    name: str
    message: str
    stack: Optional[str] = None


class PlaywrightExecuteTab(BaseModel):
    """
    Where the code ran. url is from when it ended, or empty if it could not be
    read; created, whether it opened the tab.
    """

    model_config = ConfigDict(populate_by_name=True)

    target_id: str = Field(alias="targetId")
    url: str
    created: bool


class PlaywrightExecuteResponse(BaseModel):
    """success is False when the code threw or ran out of time.

    ran is whether it started. If not, nothing happened and a retry is safe.
    """

    model_config = ConfigDict(populate_by_name=True)

    success: bool
    ran: bool
    result: Any = None
    stdout: str = ""
    stderr: str = ""
    error: Optional[SessionCodeError] = None
    tab: Optional[PlaywrightExecuteTab] = None
    duration_ms: int = Field(alias="durationMs")
    truncated: bool = False
