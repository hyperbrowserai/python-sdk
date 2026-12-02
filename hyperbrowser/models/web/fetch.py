from __future__ import annotations
from pydantic import BaseModel, ConfigDict, Field
from typing import Any, Dict, List, Optional
from .common import (
    FetchOutputOptions,
    FetchBrowserOptions,
    FetchNavigationOptions,
    FetchCacheOptions,
    FetchActionsOptions,
)
from .branding import BrandingProfile
from hyperbrowser.models.consts import FetchStatus, FetchStealthMode


class FetchParams(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    url: str
    stealth: Optional[FetchStealthMode] = Field(
        default=None, serialization_alias="stealth"
    )
    outputs: Optional[FetchOutputOptions] = Field(
        default=None, serialization_alias="outputs"
    )
    browser: Optional[FetchBrowserOptions] = Field(
        default=None, serialization_alias="browser"
    )
    navigation: Optional[FetchNavigationOptions] = Field(
        default=None, serialization_alias="navigation"
    )
    cache: Optional[FetchCacheOptions] = Field(
        default=None, serialization_alias="cache"
    )
    actions: Optional[FetchActionsOptions] = Field(
        default=None, serialization_alias="actions"
    )


class FetchActionError(BaseModel):
    model_config = ConfigDict(populate_by_alias=True)

    name: Optional[str] = None
    message: str


class FetchActionFailure(BaseModel):
    """A step that failed. Only reported in ``bestEffort`` mode."""

    model_config = ConfigDict(populate_by_alias=True)

    step_index: int = Field(alias="stepIndex")
    step: Dict[str, Any]
    page_url_at_failure: Optional[str] = Field(default=None, alias="pageUrlAtFailure")
    timeout_ms_applied: int = Field(alias="timeoutMsApplied")
    timed_out: bool = Field(alias="timedOut")
    error: FetchActionError


class FetchActionResult(BaseModel):
    """The value returned by a ``js`` step."""

    model_config = ConfigDict(populate_by_alias=True)

    step_index: int = Field(alias="stepIndex")
    value: Any = None


class FetchActionReplay(BaseModel):
    model_config = ConfigDict(populate_by_alias=True)

    strict_mode: bool = Field(alias="strictMode")
    failures: List[FetchActionFailure]
    results: List[FetchActionResult]


class FetchResponseData(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    metadata: Optional[Dict[str, Any]] = None
    # HTTP status of the page the content came from. None when the browser
    # received no response.
    status_code: Optional[int] = Field(default=None, alias="statusCode")
    # URL the page ended on after redirects. For a document such as a PDF, the
    # URL of the downloaded file.
    final_url: Optional[str] = Field(default=None, alias="finalUrl")
    html: Optional[str] = None
    markdown: Optional[str] = None
    links: Optional[List[str]] = None
    screenshot: Optional[str] = None
    json_: Optional[dict] = Field(
        default=None, alias="json", serialization_alias="json"
    )
    branding: Optional[BrandingProfile] = None
    action_replay: Optional[FetchActionReplay] = Field(
        default=None, alias="actionReplay"
    )


class FetchResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    job_id: str = Field(alias="jobId")
    status: FetchStatus
    error: Optional[str] = None
    data: Optional[FetchResponseData] = None
