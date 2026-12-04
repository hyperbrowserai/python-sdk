from typing import List, Literal, Optional, Union

from typing_extensions import Required, TypeAlias, TypedDict

from hyperbrowser.models.consts import (
    Country,
    ISO639_1,
    OperatingSystem,
    Platform,
    SessionEventLogType,
    SessionRegion,
    State,
)


SessionStatus = Literal["active", "closed", "error", "close-error"]
BrowserMemorySize = Literal["small", "medium", "large"]
CaptchaSolverType = Union[Literal["visual"], str]
CaptchaEvaluationType = Literal[
    "turnstile",
    "cloudflare-challenge",
    "aliexpress",
    "recaptcha",
    "recaptcha-visual",
    "amazon",
]
CaptchaEvaluationTarget = CaptchaEvaluationType
BrowserDevice = Literal["desktop", "mobile"]


class ScreenConfig(TypedDict, total=False):
    """Browser viewport dimensions in pixels."""

    width: int
    height: int


class UpdateSessionProfileParams(TypedDict, total=False):
    """Profile persistence settings for a running session."""

    persist_changes: Optional[bool]
    persist_network_cache: Optional[bool]


class UpdateSessionProxyLocationParams(TypedDict, total=False):
    """Geographic proxy location for a running session."""

    country: Optional[Country]
    state: Optional[State]
    city: Optional[str]


class UpdateSessionProxyParams(TypedDict, total=False):
    """Proxy settings to apply to a running session."""

    enabled: Required[bool]
    static_ip_id: Optional[str]
    location: Optional[UpdateSessionProxyLocationParams]


class UpdateSessionScreenParams(TypedDict):
    """Viewport dimensions to apply to a running session."""

    width: int
    height: int


class SessionGetParams(TypedDict, total=False):
    """Optional parameters for retrieving a browser session."""

    live_view_ttl_seconds: Optional[int]


class SessionListParams(TypedDict, total=False):
    """Filters and pagination for listing browser sessions."""

    status: Optional[SessionStatus]
    page: int
    limit: int


class CreateSessionProfile(TypedDict, total=False):
    """Profile configuration for a new browser session."""

    id: Optional[str]
    persist_changes: Optional[bool]
    persist_network_cache: Optional[bool]


class ImageCaptchaParam(TypedDict):
    """Selectors describing an image CAPTCHA challenge."""

    image_selector: str
    input_selector: str


class CaptchaEvaluationParams(TypedDict, total=False):
    """Parameters for manually evaluating CAPTCHA solving."""

    captcha: Optional[CaptchaEvaluationType]
    captcha_type: Optional[CaptchaEvaluationType]
    text: Optional[CaptchaEvaluationType]
    iterations: Optional[int]
    max_iterations: Optional[int]
    solver_type: Optional[CaptchaSolverType]
    image_captcha_params: Optional[List[ImageCaptchaParam]]
    use_gemini_captcha_solver: Optional[bool]
    use_ultra_stealth: Optional[bool]


class StartSessionFromSnapshotParams(TypedDict):
    """Snapshot to restore when creating a browser session."""

    snapshot_id: str


class WebBotAuthParams(TypedDict, total=False):
    """Hosts to limit Web Bot Auth signing to: hostnames such as "example.com",
    each also covering its subdomains."""

    only_domains: List[str]


class ProxyRoute(TypedDict):
    """Sends traffic for matching hosts through the session's proxy ("default")
    or straight out ("direct"). A pattern is a hostname, "*.example.com" or "*"."""

    match: Union[str, List[str]]
    proxy: Literal["direct", "default"]


class SessionCredentialSecret(TypedDict):
    """Attaches a secret, by name, to a new session."""

    secret: str


class SessionCredentialVault(TypedDict):
    """Attaches the secrets of a stored vault, by name, to a new session."""

    vault: str


class SessionCredentialOnePassword(TypedDict):
    """Attaches an ``op_token`` secret, by name, to a new session so fills
    may type 1Password fields it can read. Sent as ``{"onePassword": name}``."""

    one_password: str


# A plain secret name is shorthand for {"secret": name}.
SessionCredentialInput: TypeAlias = Union[
    str,
    SessionCredentialSecret,
    SessionCredentialVault,
    SessionCredentialOnePassword,
]


class CreateSessionParams(TypedDict, total=False):
    """Configuration for creating a browser session."""

    enable_web_mcp: Optional[bool]
    web_bot_auth: Optional[Union[bool, WebBotAuthParams]]
    proxy_routes: Optional[List[ProxyRoute]]
    use_ultra_stealth: bool
    use_stealth: bool
    use_proxy: bool
    proxy_server: Optional[str]
    proxy_server_password: Optional[str]
    proxy_server_username: Optional[str]
    proxy_country: Optional[Country]
    proxy_state: Optional[State]
    proxy_city: Optional[str]
    operating_systems: Optional[List[OperatingSystem]]
    device: Optional[List[BrowserDevice]]
    platform: Optional[List[Platform]]
    locales: List[ISO639_1]
    screen: Optional[ScreenConfig]
    solve_captchas: bool
    solver_type: Optional[CaptchaSolverType]
    adblock: bool
    trackers: bool
    annoyances: bool
    enable_web_recording: Optional[bool]
    enable_video_web_recording: Optional[bool]
    enable_log_capture: Optional[bool]
    profile: Optional[CreateSessionProfile]
    extension_ids: Optional[List[str]]
    static_ip_id: Optional[str]
    accept_cookies: Optional[bool]
    url_blocklist: Optional[List[str]]
    browser_args: Optional[List[str]]
    disabled_external_protocols: Optional[List[str]]
    save_downloads: Optional[bool]
    image_captcha_params: Optional[List[ImageCaptchaParam]]
    timeout_minutes: Optional[int]
    allow_internet_access: Optional[bool]
    allow_out: Optional[List[str]]
    deny_out: Optional[List[str]]
    enable_window_manager: Optional[bool]
    enable_window_manager_taskbar: Optional[bool]
    region: Optional[SessionRegion]
    view_only_live_view: Optional[bool]
    allow_on_geolocation_prompt: Optional[bool]
    disable_password_manager: Optional[bool]
    enable_always_open_pdf_externally: Optional[bool]
    append_timestamp_to_downloads: Optional[bool]
    show_scrollbars: Optional[bool]
    live_view_ttl_seconds: Optional[int]
    replace_native_elements: Optional[bool]
    disable_post_quantum_key_agreement: Optional[bool]
    disable_software_webgl: Optional[bool]
    enable_webgl_fingerprinting: Optional[bool]  # Deprecated: ignored by the server
    browser_memory_size: Optional[BrowserMemorySize]
    start_from_snapshot: Optional[StartSessionFromSnapshotParams]
    credentials: Optional[List[SessionCredentialInput]]


class UpdateSessionSolveCaptchasParams(TypedDict, total=False):
    """CAPTCHA solver settings for a running session."""

    solver_type: Optional[CaptchaSolverType]


class SessionEventLogListParams(TypedDict, total=False):
    """Filters and pagination for session event logs."""

    page: Optional[int]
    limit: Optional[int]
    start_timestamp: Optional[int]
    end_timestamp: Optional[int]
    target_id: Optional[str]
    types: Optional[List[SessionEventLogType]]


SessionLogLevel = Literal["log", "debug", "info", "error", "warning"]
SessionLogOrder = Literal["asc", "desc"]
SessionNetworkMethod = Literal[
    "GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"
]


class SessionConsoleParams(TypedDict, total=False):
    """Filters and pagination for session console logs."""

    log_levels: Optional[List[SessionLogLevel]]
    search: Optional[str]
    after_timestamp: Optional[int]
    before_timestamp: Optional[int]
    order: Optional[SessionLogOrder]
    limit: Optional[int]


class SessionNetworkParams(TypedDict, total=False):
    """Filters and pagination for session network logs."""

    methods: Optional[List[SessionNetworkMethod]]
    status_codes: Optional[List[Union[str, int]]]
    search: Optional[str]
    after_timestamp: Optional[int]
    before_timestamp: Optional[int]
    order: Optional[SessionLogOrder]
    limit: Optional[int]


__all__ = [
    "SessionCredentialInput",
    "SessionCredentialOnePassword",
    "SessionCredentialSecret",
    "SessionCredentialVault",
    "BrowserDevice",
    "BrowserMemorySize",
    "CaptchaEvaluationParams",
    "CaptchaEvaluationTarget",
    "CaptchaEvaluationType",
    "CaptchaSolverType",
    "CreateSessionParams",
    "CreateSessionProfile",
    "ImageCaptchaParam",
    "ProxyRoute",
    "ScreenConfig",
    "SessionConsoleParams",
    "SessionEventLogListParams",
    "SessionGetParams",
    "SessionListParams",
    "SessionLogLevel",
    "SessionLogOrder",
    "SessionNetworkMethod",
    "SessionNetworkParams",
    "SessionStatus",
    "StartSessionFromSnapshotParams",
    "UpdateSessionProfileParams",
    "UpdateSessionProxyLocationParams",
    "UpdateSessionProxyParams",
    "UpdateSessionScreenParams",
    "UpdateSessionSolveCaptchasParams",
    "WebBotAuthParams",
]
