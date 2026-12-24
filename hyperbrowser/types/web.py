from typing import Dict, List, Literal, Optional, Union

from typing_extensions import Required, TypeAlias, TypedDict

from hyperbrowser.models.consts import (
    Country,
    FetchActionsMode,
    FetchClickButton,
    FetchSanitizeMode,
    FetchScreenshotFormat,
    FetchScrollTarget,
    FetchStealthMode,
    FetchWaitLoadState,
    FetchWaitSelectorState,
    FetchWaitUntil,
    OperatingSystem,
    State,
)
from hyperbrowser.models.web.search import WebSearchFiletype

from ._json import JSONSchemaInput
from .session import ScreenConfig


class FetchOutputScreenshotOptions(TypedDict, total=False):
    """Screenshot-specific output settings for Web Fetch."""

    full_page: Optional[bool]
    format: Optional[FetchScreenshotFormat]
    crop_to_content: Optional[bool]
    crop_to_content_max_height: Optional[int]
    crop_to_content_min_height: Optional[int]


class FetchStorageStateOptions(TypedDict, total=False):
    """Browser storage values to seed during Web Fetch."""

    local_storage: Optional[Dict[str, str]]
    session_storage: Optional[Dict[str, str]]


class FetchBrowserLocationOptions(TypedDict, total=False):
    """Geographic browser location for Web Fetch."""

    country: Optional[Country]
    state: Optional[State]
    city: Optional[str]


class FetchOutputMarkdown(TypedDict):
    """Request Markdown output from Web Fetch."""

    type: Literal["markdown"]


class FetchOutputHtml(TypedDict):
    """Request HTML output from Web Fetch."""

    type: Literal["html"]


class FetchOutputLinks(TypedDict):
    """Request extracted link output from Web Fetch."""

    type: Literal["links"]


class FetchOutputScreenshot(FetchOutputScreenshotOptions, total=False):
    """Request screenshot output from Web Fetch."""

    type: Required[Literal["screenshot"]]


class FetchOutputJsonOptions(TypedDict, total=False):
    """Prompt and schema options for structured JSON output."""

    prompt: Optional[str]
    schema: Optional[JSONSchemaInput]


class FetchOutputJson(FetchOutputJsonOptions, total=False):
    """Request schema-guided JSON output from Web Fetch."""

    type: Required[Literal["json"]]


class FetchOutputBranding(TypedDict):
    """Request detected branding output from Web Fetch."""

    type: Literal["branding"]


FetchOutputFormat: TypeAlias = Union[
    FetchOutputMarkdown,
    FetchOutputHtml,
    FetchOutputLinks,
    FetchOutputScreenshot,
    FetchOutputJson,
    FetchOutputBranding,
    Literal["markdown", "html", "links", "screenshot", "branding"],
]


class FetchOutputOptions(TypedDict, total=False):
    """Output formats and content filtering for Web Fetch."""

    formats: Optional[List[FetchOutputFormat]]
    sanitize: Optional[FetchSanitizeMode]
    include_selectors: Optional[List[str]]
    exclude_selectors: Optional[List[str]]
    storage_state: Optional[FetchStorageStateOptions]


class FetchBrowserOptions(TypedDict, total=False):
    """Browser profile, viewport, CAPTCHA, and location options."""

    screen: Optional[ScreenConfig]
    profile_id: Optional[str]
    solve_captchas: Optional[bool]
    location: Optional[FetchBrowserLocationOptions]
    operating_system: Optional[OperatingSystem]
    disable_software_webgl: Optional[bool]


class FetchNavigationOptions(TypedDict, total=False):
    """Navigation timing and wait behavior for Web Fetch."""

    wait_until: Optional[FetchWaitUntil]
    timeout_ms: Optional[int]
    wait_for: Optional[int]


class FetchCacheOptions(TypedDict, total=False):
    """Cache freshness settings for Web Fetch."""

    max_age_seconds: Optional[int]


class FetchClickAction(TypedDict, total=False):
    """Click the element matching a CSS selector."""

    type: Required[Literal["click"]]
    selector: Required[str]
    button: Optional[FetchClickButton]
    double_click: Optional[bool]
    timeout_ms: Optional[int]


class FetchTypeAction(TypedDict, total=False):
    """Type text into the element matching a CSS selector."""

    type: Required[Literal["type"]]
    selector: Required[str]
    text: Required[str]
    delay_ms: Optional[int]
    clear: Optional[bool]
    timeout_ms: Optional[int]


class FetchScrollDeltaAction(TypedDict, total=False):
    """Scroll the page by a pixel offset."""

    type: Required[Literal["scroll"]]
    delta_y: Required[int]
    delta_x: Optional[int]
    timeout_ms: Optional[int]


class FetchScrollToAction(TypedDict, total=False):
    """Scroll to the start or end of the page."""

    type: Required[Literal["scroll"]]
    to: Required[FetchScrollTarget]
    timeout_ms: Optional[int]


class FetchWaitDurationAction(TypedDict):
    """Wait for a fixed duration."""

    type: Literal["wait"]
    until: Literal["duration"]
    duration_ms: int


class FetchWaitSelectorAction(TypedDict, total=False):
    """Wait for an element matching a CSS selector."""

    type: Required[Literal["wait"]]
    until: Required[Literal["selector"]]
    selector: Required[str]
    state: Optional[FetchWaitSelectorState]
    timeout_ms: Optional[int]


class FetchWaitStateAction(TypedDict, total=False):
    """Wait for a page load state."""

    type: Required[Literal["wait"]]
    until: Required[Literal["state"]]
    state: Required[FetchWaitLoadState]
    timeout_ms: Optional[int]
    idle_time_ms: Optional[int]


class FetchJsAction(TypedDict, total=False):
    """Run JavaScript in the page. The value is returned in ``action_replay``."""

    type: Required[Literal["js"]]
    code: Required[str]
    timeout_ms: Optional[int]


FetchActionStep: TypeAlias = Union[
    FetchClickAction,
    FetchTypeAction,
    FetchScrollDeltaAction,
    FetchScrollToAction,
    FetchWaitDurationAction,
    FetchWaitSelectorAction,
    FetchWaitStateAction,
    FetchJsAction,
]


class FetchActionsOptions(TypedDict, total=False):
    """Browser actions to run on the page before Web Fetch collects outputs."""

    steps: Optional[List[FetchActionStep]]
    timeout_ms: Optional[int]
    mode: Optional[FetchActionsMode]


class FetchParams(TypedDict, total=False):
    """Parameters for fetching and processing one web page."""

    url: Required[str]
    fast_mode: Optional[bool]
    stealth: Optional[FetchStealthMode]
    outputs: Optional[FetchOutputOptions]
    browser: Optional[FetchBrowserOptions]
    navigation: Optional[FetchNavigationOptions]
    cache: Optional[FetchCacheOptions]
    actions: Optional[FetchActionsOptions]


class StartBatchFetchJobParams(TypedDict, total=False):
    """Parameters for starting a batch Web Fetch job."""

    urls: Required[List[str]]
    stealth: Optional[FetchStealthMode]
    outputs: Optional[FetchOutputOptions]
    browser: Optional[FetchBrowserOptions]
    navigation: Optional[FetchNavigationOptions]
    cache: Optional[FetchCacheOptions]


class GetBatchFetchJobParams(TypedDict, total=False):
    """Pagination parameters for retrieving a batch fetch job."""

    page: Optional[int]
    batch_size: Optional[int]


class WebCrawlOptions(TypedDict, total=False):
    """Link traversal and URL filtering options for Web Crawl."""

    max_pages: Optional[int]
    ignore_sitemap: Optional[bool]
    follow_links: Optional[bool]
    exclude_patterns: Optional[List[str]]
    include_patterns: Optional[List[str]]


class StartWebCrawlJobParams(TypedDict, total=False):
    """Parameters for starting a Web Crawl job."""

    url: Required[str]
    stealth: Optional[FetchStealthMode]
    outputs: Optional[FetchOutputOptions]
    browser: Optional[FetchBrowserOptions]
    navigation: Optional[FetchNavigationOptions]
    cache: Optional[FetchCacheOptions]
    crawl_options: Optional[WebCrawlOptions]


class GetWebCrawlJobParams(TypedDict, total=False):
    """Pagination parameters for retrieving a Web Crawl job."""

    page: Optional[int]
    batch_size: Optional[int]


class WebSearchFilters(TypedDict, total=False):
    """Query filters for Web Search."""

    exact_phrase: Optional[bool]
    semantic_phrase: Optional[bool]
    exclude_terms: Optional[List[str]]
    boost_terms: Optional[List[str]]
    filetype: Optional[WebSearchFiletype]
    site: Optional[str]
    exclude_site: Optional[str]
    intitle: Optional[str]
    inurl: Optional[str]


class WebSearchLocation(TypedDict, total=False):
    """Geographic location used to localize Web Search."""

    country: Optional[Country]
    state: Optional[State]
    city: Optional[str]


class WebSearchParams(TypedDict, total=False):
    """Parameters for a Web Search request."""

    query: Required[str]
    page: Optional[int]
    max_age_seconds: Optional[int]
    location: Optional[WebSearchLocation]
    filters: Optional[WebSearchFilters]


__all__ = [
    "FetchActionStep",
    "FetchActionsOptions",
    "FetchClickAction",
    "FetchJsAction",
    "FetchScrollDeltaAction",
    "FetchScrollToAction",
    "FetchTypeAction",
    "FetchWaitDurationAction",
    "FetchWaitSelectorAction",
    "FetchWaitStateAction",
    "FetchBrowserLocationOptions",
    "FetchBrowserOptions",
    "FetchCacheOptions",
    "FetchNavigationOptions",
    "FetchOutputBranding",
    "FetchOutputFormat",
    "FetchOutputHtml",
    "FetchOutputJson",
    "FetchOutputJsonOptions",
    "FetchOutputLinks",
    "FetchOutputMarkdown",
    "FetchOutputOptions",
    "FetchOutputScreenshot",
    "FetchOutputScreenshotOptions",
    "FetchParams",
    "FetchStorageStateOptions",
    "GetBatchFetchJobParams",
    "GetWebCrawlJobParams",
    "StartBatchFetchJobParams",
    "StartWebCrawlJobParams",
    "WebCrawlOptions",
    "WebSearchFilters",
    "WebSearchLocation",
    "WebSearchParams",
]
