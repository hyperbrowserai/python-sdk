"""Requests and responses for code run next to a session's browser."""

from datetime import datetime
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class PlaywrightExecuteParams(BaseModel):
    """
    code: JavaScript or TypeScript run as the body of an async function.
    ``page``, ``context`` and ``browser`` are Playwright objects for the
    session's browser, and what it returns becomes ``result``.

    executor: Executors run at the same time, each with a tab of its own. Calls
    to one executor run one after another. The default one uses the tab
    in front.

    target_id: Tab the default executor runs in. Needed when several tabs are
    open and it is not certain which one is in front, which is an error that
    lists them. While your own Playwright is connected and several tabs are
    open, that is every call.
    """

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    code: str = Field(min_length=1)
    executor: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    target_id: Optional[str] = Field(default=None, serialization_alias="targetId")
    timeout_seconds: int = Field(
        default=60, ge=1, le=120, strict=True, serialization_alias="timeoutSeconds"
    )


class ReplExecuteParams(BaseModel):
    """
    code: JavaScript to evaluate. Top-level variables stay for later calls.
    Only what it prints with ``repl.write()``, ``console`` or
    ``repl.emitImage()`` is returned.

    reset: Start a fresh REPL first.

    target_id: Tab to use from now on. The REPL starts in the tab in front and
    then stays in its tab. Once that tab closes, code that uses ``page`` fails
    until you name another here or pass ``reset``.
    """

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    code: str = Field(min_length=1)
    reset: bool = False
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
    """Where the code ran. url is from when it ended; created, whether it opened the tab."""

    model_config = ConfigDict(populate_by_name=True)

    target_id: str = Field(alias="targetId")
    url: str
    created: bool


class PlaywrightExecuteResponse(BaseModel):
    """success is False when the code threw or ran out of time."""

    model_config = ConfigDict(populate_by_name=True)

    success: bool
    result: Any = None
    stdout: str = ""
    stderr: str = ""
    error: Optional[SessionCodeError] = None
    tab: Optional[PlaywrightExecuteTab] = None
    executor: str
    duration_ms: int = Field(alias="durationMs")
    truncated: bool = False


class PlaywrightExecutor(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str
    state: str
    target_id: Optional[str] = Field(default=None, alias="targetId")
    created_at: Optional[datetime] = Field(default=None, alias="createdAt")
    last_used_at: Optional[datetime] = Field(default=None, alias="lastUsedAt")


class PlaywrightExecutorsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    executors: List[PlaywrightExecutor]
    playwright_version: str = Field(alias="playwrightVersion")


class ReplContent(BaseModel):
    """Text the code printed (channel, text) or an image (mime_type, base64 data)."""

    model_config = ConfigDict(populate_by_name=True)

    type: Literal["text", "image"]
    channel: Optional[Literal["write", "stdout", "stderr"]] = None
    text: Optional[str] = None
    mime_type: Optional[str] = Field(default=None, alias="mimeType")
    data: Optional[str] = None


class ReplExecuteResponse(BaseModel):
    """success is False when the code threw or ran out of time.

    repl_id changes when the REPL was replaced, which loses its variables.
    repl_terminated says this call ended it; the next call starts a fresh one.
    """

    model_config = ConfigDict(populate_by_name=True)

    success: bool
    repl_id: str = Field(alias="replId")
    content: List[ReplContent]
    content_truncated: bool = Field(default=False, alias="contentTruncated")
    duration_ms: int = Field(alias="durationMs")
    error: Optional[SessionCodeError] = None
    tab: Optional[PlaywrightExecuteTab] = None
    repl_terminated: bool = Field(default=False, alias="replTerminated")
