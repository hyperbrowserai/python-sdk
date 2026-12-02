from __future__ import annotations
from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field, ConfigDict
from hyperbrowser.models.consts import (
    FetchActionsMode,
    FetchClickButton,
    FetchScreenshotFormat,
    FetchScrollTarget,
    FetchWaitLoadState,
    FetchWaitSelectorState,
    FetchWaitUntil,
    PageStatus,
    Country,
    State,
    FetchSanitizeMode,
    OperatingSystem,
)
from hyperbrowser.models.session import ScreenConfig
from hyperbrowser.models.web.branding import BrandingProfile


class FetchOutputScreenshotOptions(BaseModel):
    """
    Options for screenshot output.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    full_page: Optional[bool] = Field(default=None, serialization_alias="fullPage")
    format: Optional[FetchScreenshotFormat] = Field(
        default=None, serialization_alias="format"
    )
    crop_to_content: Optional[bool] = Field(
        default=None, serialization_alias="cropToContent"
    )
    crop_to_content_max_height: Optional[int] = Field(
        default=None, serialization_alias="cropToContentMaxHeight"
    )
    crop_to_content_min_height: Optional[int] = Field(
        default=None, serialization_alias="cropToContentMinHeight"
    )


class FetchStorageStateOptions(BaseModel):
    """
    Storage state to apply before fetching.
    """

    local_storage: Optional[Dict[str, str]] = Field(
        default=None, serialization_alias="localStorage"
    )
    session_storage: Optional[Dict[str, str]] = Field(
        default=None, serialization_alias="sessionStorage"
    )


class FetchBrowserLocationOptions(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    country: Optional[Country] = Field(default=None, serialization_alias="country")
    state: Optional[State] = Field(default=None, serialization_alias="state")
    city: Optional[str] = Field(default=None, serialization_alias="city")


class PageData(BaseModel):
    """
    Output data for a fetched page.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    url: str
    status: PageStatus
    error: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    # HTTP status of the page the content came from. None when the browser
    # received no response.
    status_code: Optional[int] = Field(default=None, alias="statusCode")
    # URL the page ended on after redirects. For a document such as a PDF, the
    # URL of the downloaded file.
    final_url: Optional[str] = Field(default=None, alias="finalUrl")
    markdown: Optional[str] = None
    html: Optional[str] = None
    links: Optional[List[str]] = None
    screenshot: Optional[str] = None
    json_: Optional[Dict[str, Any]] = Field(
        default=None, alias="json", serialization_alias="json"
    )
    branding: Optional[BrandingProfile] = None


class FetchOutputMarkdown(BaseModel):
    type: Literal["markdown"]


class FetchOutputHtml(BaseModel):
    type: Literal["html"]


class FetchOutputLinks(BaseModel):
    type: Literal["links"]


class FetchOutputScreenshot(FetchOutputScreenshotOptions):
    type: Literal["screenshot"]


class FetchOutputJsonOptions(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    prompt: Optional[str] = Field(default=None, serialization_alias="prompt")
    schema_: Optional[Any] = Field(
        default=None, alias="schema", serialization_alias="schema"
    )


class FetchOutputJson(FetchOutputJsonOptions):
    type: Literal["json"]


class FetchOutputBranding(BaseModel):
    type: Literal["branding"]


FetchOutputFormat = Union[
    FetchOutputMarkdown,
    FetchOutputHtml,
    FetchOutputLinks,
    FetchOutputScreenshot,
    FetchOutputJson,
    FetchOutputBranding,
    Literal["markdown", "html", "links", "screenshot", "branding"],
]


class FetchOutputOptions(BaseModel):
    model_config = ConfigDict(populate_by_alias=True)

    formats: Optional[List[FetchOutputFormat]] = Field(
        default=None, serialization_alias="formats"
    )
    sanitize: Optional[FetchSanitizeMode] = Field(
        default=None, serialization_alias="sanitize"
    )
    include_selectors: Optional[List[str]] = Field(
        default=None, serialization_alias="includeSelectors"
    )
    exclude_selectors: Optional[List[str]] = Field(
        default=None, serialization_alias="excludeSelectors"
    )
    storage_state: Optional[FetchStorageStateOptions] = Field(
        default=None, serialization_alias="storageState"
    )


class FetchBrowserOptions(BaseModel):
    model_config = ConfigDict(populate_by_alias=True)

    screen: Optional[ScreenConfig] = Field(default=None, serialization_alias="screen")
    profile_id: Optional[str] = Field(default=None, serialization_alias="profileId")
    solve_captchas: Optional[bool] = Field(
        default=None, serialization_alias="solveCaptchas"
    )
    location: Optional[FetchBrowserLocationOptions] = Field(
        default=None, serialization_alias="location"
    )
    operating_system: Optional[OperatingSystem] = Field(
        default=None, serialization_alias="operatingSystem"
    )
    disable_software_webgl: Optional[bool] = Field(
        default=None, serialization_alias="disableSoftwareWebGL"
    )


class FetchNavigationOptions(BaseModel):
    model_config = ConfigDict(populate_by_alias=True)

    wait_until: Optional[FetchWaitUntil] = Field(
        default=None, serialization_alias="waitUntil"
    )
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")
    wait_for: Optional[int] = Field(default=None, serialization_alias="waitFor")


class FetchCacheOptions(BaseModel):
    model_config = ConfigDict(populate_by_alias=True)

    max_age_seconds: Optional[int] = Field(
        default=None, serialization_alias="maxAgeSeconds"
    )


class _FetchActionStepModel(BaseModel):
    model_config = ConfigDict(populate_by_alias=True, extra="forbid")


class FetchClickAction(_FetchActionStepModel):
    """Click the element matching a CSS selector."""

    type: Literal["click"]
    selector: str
    button: Optional[FetchClickButton] = Field(
        default=None, serialization_alias="button"
    )
    double_click: Optional[bool] = Field(
        default=None, serialization_alias="doubleClick"
    )
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


class FetchTypeAction(_FetchActionStepModel):
    """Type text into the element matching a CSS selector."""

    type: Literal["type"]
    selector: str
    text: str
    delay_ms: Optional[int] = Field(default=None, serialization_alias="delayMs")
    clear: Optional[bool] = Field(default=None, serialization_alias="clear")
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


class FetchScrollDeltaAction(_FetchActionStepModel):
    """Scroll the page by a pixel offset."""

    type: Literal["scroll"]
    delta_y: int = Field(serialization_alias="deltaY")
    delta_x: Optional[int] = Field(default=None, serialization_alias="deltaX")
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


class FetchScrollToAction(_FetchActionStepModel):
    """Scroll to the start or end of the page."""

    type: Literal["scroll"]
    to: FetchScrollTarget
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


class FetchWaitDurationAction(_FetchActionStepModel):
    """Wait for a fixed duration."""

    type: Literal["wait"]
    until: Literal["duration"]
    duration_ms: int = Field(serialization_alias="durationMs")


class FetchWaitSelectorAction(_FetchActionStepModel):
    """Wait for an element matching a CSS selector."""

    type: Literal["wait"]
    until: Literal["selector"]
    selector: str
    state: Optional[FetchWaitSelectorState] = Field(
        default=None, serialization_alias="state"
    )
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


class FetchWaitStateAction(_FetchActionStepModel):
    """Wait for a page load state."""

    type: Literal["wait"]
    until: Literal["state"]
    state: FetchWaitLoadState
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")
    idle_time_ms: Optional[int] = Field(default=None, serialization_alias="idleTimeMs")


class FetchJsAction(_FetchActionStepModel):
    """Run JavaScript in the page. The value is returned in ``action_replay``."""

    type: Literal["js"]
    code: str
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


FetchActionStep = Union[
    FetchClickAction,
    FetchTypeAction,
    FetchScrollDeltaAction,
    FetchScrollToAction,
    FetchWaitDurationAction,
    FetchWaitSelectorAction,
    FetchWaitStateAction,
    FetchJsAction,
]


class FetchActionsOptions(BaseModel):
    """Browser actions to run on the page before Web Fetch collects outputs."""

    model_config = ConfigDict(populate_by_alias=True, extra="forbid")

    steps: Optional[List[FetchActionStep]] = Field(
        default=None, serialization_alias="steps"
    )
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")
    mode: Optional[FetchActionsMode] = Field(default=None, serialization_alias="mode")
