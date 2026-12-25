from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

from hyperbrowser.models.consts import (
    ISO639_1,
    Country,
    DownloadsStatus,
    OperatingSystem,
    Platform,
    RecordingStatus,
    State,
    SessionRegion,
    SessionEventLogType,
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
VideoRecordingStatus = Literal["recording", "processing", "completed", "failed"]
VideoRecordingStopReason = Literal[
    "requested", "max_duration", "session_ended", "session_paused", "error"
]


class BasicResponse(BaseModel):
    """
    Represents a basic Hyperbrowser response.
    """

    success: bool


class ScreenConfig(BaseModel):
    """
    Screen configuration parameters for browser session.
    """

    width: int = Field(default=1280, serialization_alias="width")
    height: int = Field(default=720, serialization_alias="height")


class SessionProfile(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    id: str = Field(alias="id")
    persist_changes: Optional[bool] = Field(
        default=None, alias="persistChanges", serialization_alias="persistChanges"
    )
    persist_network_cache: Optional[bool] = Field(
        default=None,
        alias="persistNetworkCache",
        serialization_alias="persistNetworkCache",
    )


class SessionWebBotAuth(BaseModel):
    """
    How a session signs its requests with Web Bot Auth.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    signature_agent: str = Field(alias="signatureAgent")
    """The identity the session signs as, e.g. "https://www.hyperbrowser.ai"."""
    only_domains: Optional[List[str]] = Field(default=None, alias="onlyDomains")
    """Present when signing is limited to these hostnames and their subdomains."""


class UpdateSessionProfileParams(BaseModel):
    """
    Parameters for updating session profile persistence settings.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    persist_changes: Optional[bool] = Field(
        default=None, serialization_alias="persistChanges"
    )
    persist_network_cache: Optional[bool] = Field(
        default=None,
        serialization_alias="persistNetworkCache",
    )


class UpdateSessionProxyLocationParams(BaseModel):
    """
    Managed proxy geolocation overrides for a running session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    country: Optional[Country] = Field(default=None, serialization_alias="country")
    state: Optional[State] = Field(default=None, serialization_alias="state")
    city: Optional[str] = Field(default=None, serialization_alias="city")


class UpdateSessionProxyParams(BaseModel):
    """
    Parameters for enabling, disabling, or reconfiguring a session proxy.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    enabled: bool = Field(serialization_alias="enabled")
    static_ip_id: Optional[str] = Field(default=None, serialization_alias="staticIpId")
    location: Optional[UpdateSessionProxyLocationParams] = Field(
        default=None,
        serialization_alias="location",
    )


class UpdateSessionScreenParams(BaseModel):
    """
    Parameters for updating the screen size of a running session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    width: int = Field(serialization_alias="width")
    height: int = Field(serialization_alias="height")


class SessionLaunchState(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    enable_web_mcp: Optional[bool] = Field(default=None, alias="enableWebMcp")
    web_bot_auth: Optional[SessionWebBotAuth] = Field(default=None, alias="webBotAuth")
    """Present only for a session that signs its requests with Web Bot Auth."""

    use_ultra_stealth: Optional[bool] = Field(default=None, alias="useUltraStealth")
    use_stealth: Optional[bool] = Field(default=None, alias="useStealth")
    use_proxy: Optional[bool] = Field(default=None, alias="useProxy")
    solve_captchas: Optional[bool] = Field(default=None, alias="solveCaptchas")
    adblock: Optional[bool] = Field(default=None, alias="adblock")
    trackers: Optional[bool] = Field(default=None, alias="trackers")
    annoyances: Optional[bool] = Field(default=None, alias="annoyances")
    screen: Optional[ScreenConfig] = Field(default=None, alias="screen")
    enable_web_recording: Optional[bool] = Field(
        default=None, alias="enableWebRecording"
    )
    enable_video_web_recording: Optional[bool] = Field(
        default=None, alias="enableVideoWebRecording"
    )
    enable_log_capture: Optional[bool] = Field(default=None, alias="enableLogCapture")
    allow_internet_access: Optional[bool] = Field(
        default=None, alias="allowInternetAccess"
    )
    allow_out: Optional[List[str]] = Field(default=None, alias="allowOut")
    deny_out: Optional[List[str]] = Field(default=None, alias="denyOut")
    accept_cookies: Optional[bool] = Field(default=None, alias="acceptCookies")
    solver_type: Optional[CaptchaSolverType] = Field(default=None, alias="solverType")
    profile: Optional[SessionProfile] = Field(default=None, alias="profile")
    static_ip_id: Optional[str] = Field(default=None, alias="staticIpId")
    save_downloads: Optional[bool] = Field(default=None, alias="saveDownloads")
    enable_window_manager: Optional[bool] = Field(
        default=None, alias="enableWindowManager"
    )
    enable_window_manager_taskbar: Optional[bool] = Field(
        default=None, alias="enableWindowManagerTaskbar"
    )
    view_only_live_view: Optional[bool] = Field(default=None, alias="viewOnlyLiveView")
    allow_on_geolocation_prompt: Optional[bool] = Field(
        default=None, alias="allowOnGeolocationPrompt"
    )
    disable_password_manager: Optional[bool] = Field(
        default=None, alias="disablePasswordManager"
    )
    enable_always_open_pdf_externally: Optional[bool] = Field(
        default=None, alias="enableAlwaysOpenPdfExternally"
    )
    append_timestamp_to_downloads: Optional[bool] = Field(
        default=None, alias="appendTimestampToDownloads"
    )
    disable_post_quantum_key_agreement: Optional[bool] = Field(
        default=None, alias="disablePostQuantumKeyAgreement"
    )
    disable_software_webgl: Optional[bool] = Field(
        default=None, alias="disableSoftwareWebGL"
    )
    enable_webgl_fingerprinting: Optional[bool] = Field(
        default=None, alias="enableWebglFingerprinting"
    )
    """Deprecated and discontinued: WebGL fingerprinting was removed from the
    browser and the server ignores this option. Kept so existing code that
    sets or reads it keeps working."""


class SessionCreditBreakdown(BaseModel):
    """
    Breakdown of credits used by a session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    credits_used: Optional[float] = Field(default=None, alias="creditsUsed")
    browser_time_credits_used: Optional[float] = Field(
        default=None, alias="browserTimeCreditsUsed"
    )
    proxy_data_credits_used: Optional[float] = Field(
        default=None, alias="proxyDataCreditsUsed"
    )


class Session(BaseModel):
    """
    Represents a basic session in the Hyperbrowser system.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    id: str
    team_id: str = Field(alias="teamId")
    status: SessionStatus
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    start_time: Optional[int] = Field(default=None, alias="startTime")
    end_time: Optional[int] = Field(default=None, alias="endTime")
    duration: Optional[int] = None
    session_url: str = Field(alias="sessionUrl")
    proxy_data_consumed: str = Field(alias="proxyDataConsumed")
    launch_state: Optional[SessionLaunchState] = Field(
        default=None, alias="launchState"
    )
    credits_used: Optional[float] = Field(default=None, alias="creditsUsed")
    credit_breakdown: Optional[SessionCreditBreakdown] = Field(
        default=None, alias="creditBreakdown"
    )

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def parse_timestamp(cls, value: Optional[Union[str, int]]) -> Optional[int]:
        """Convert string timestamps to integers."""
        if value is None:
            return None
        if isinstance(value, str):
            return int(value)
        return value


class SessionCredential(BaseModel):
    """A secret attached to a session at creation, which fills may type."""

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    id: str
    name: str


class SessionVault(BaseModel):
    """A vault attached to a session at creation. Fills read its entries as
    they are when the fill runs."""

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    id: str
    name: str


class SessionCredentialSecret(BaseModel):
    """Attaches a secret, by name, to a new session."""

    model_config = ConfigDict(extra="forbid")

    secret: str


class SessionCredentialVault(BaseModel):
    """Attaches the secrets of a stored vault, by name, to a new session."""

    model_config = ConfigDict(extra="forbid")

    vault: str


class SessionCredentialOnePassword(BaseModel):
    """Attaches an ``op_token`` secret, by name, to a new session: fills may
    then type 1Password fields it can read (``one_password`` in
    ``sessions.credentials.fill()``). Sent as ``{"onePassword": name}``."""

    model_config = ConfigDict(extra="forbid")

    one_password: str = Field(serialization_alias="onePassword")


# A plain secret name is shorthand for SessionCredentialSecret.
SessionCredentialInput = Union[
    str,
    SessionCredentialSecret,
    SessionCredentialVault,
    SessionCredentialOnePassword,
]


class SessionDetail(Session):
    """
    Detailed session information including websocket endpoint.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    ws_endpoint: Optional[str] = Field(alias="wsEndpoint", default=None)
    computer_action_endpoint: Optional[str] = Field(
        alias="computerActionEndpoint", default=None
    )
    webdriver_endpoint: Optional[str] = Field(alias="webdriverEndpoint", default=None)
    live_url: str = Field(alias="liveUrl")
    live_domain: Optional[str] = Field(alias="liveDomain", default=None)
    token: str = Field(alias="token")
    credentials: Optional[List[SessionCredential]] = Field(
        default=None, alias="credentials"
    )
    # The vaults attached at creation, by reference.
    vaults: Optional[List[SessionVault]] = Field(default=None, alias="vaults")
    # Names the whole-session video in sessions.video_recordings, so markers
    # can be added to it. None when the session records none.
    video_recording_id: Optional[str] = Field(default=None, alias="videoRecordingId")


class SessionGetParams(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    live_view_ttl_seconds: Optional[int] = Field(
        default=None, serialization_alias="liveViewTtlSeconds"
    )


class SessionListParams(BaseModel):
    """
    Parameters for listing sessions.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    status: Optional[SessionStatus] = Field(default=None, exclude=None)
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=10, ge=1)


class SessionListResponse(BaseModel):
    """
    Response containing a list of sessions with pagination information.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    sessions: List[Session]
    total_count: int = Field(alias="totalCount")
    page: int
    per_page: int = Field(alias="perPage")

    @property
    def has_more(self) -> bool:
        """Check if there are more pages available."""
        return self.total_count > (self.page * self.per_page)

    @property
    def total_pages(self) -> int:
        """Calculate the total number of pages."""
        return -(-self.total_count // self.per_page)


class CreateSessionProfile(BaseModel):
    """
    Profile configuration parameters for browser session.
    """

    id: Optional[str] = Field(default=None, serialization_alias="id")
    persist_changes: Optional[bool] = Field(
        default=None, serialization_alias="persistChanges"
    )
    persist_network_cache: Optional[bool] = Field(
        default=None, serialization_alias="persistNetworkCache"
    )


class ImageCaptchaParam(BaseModel):
    image_selector: str = Field(serialization_alias="imageSelector")
    input_selector: str = Field(serialization_alias="inputSelector")


class CaptchaEvaluationParams(BaseModel):
    """
    Parameters for manually evaluating captchas in a running session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    captcha: Optional[CaptchaEvaluationTarget] = Field(default=None)
    captcha_type: Optional[CaptchaEvaluationTarget] = Field(
        default=None, serialization_alias="captchaType"
    )
    text: Optional[CaptchaEvaluationTarget] = Field(default=None)
    iterations: Optional[int] = Field(default=None)
    max_iterations: Optional[int] = Field(
        default=None, serialization_alias="maxIterations"
    )
    solver_type: Optional[CaptchaSolverType] = Field(
        default=None, serialization_alias="solverType"
    )
    image_captcha_params: Optional[List[ImageCaptchaParam]] = Field(
        default=None, serialization_alias="imageCaptchaParams"
    )
    use_gemini_captcha_solver: Optional[bool] = Field(
        default=None, serialization_alias="useGeminiCaptchaSolver"
    )
    use_ultra_stealth: Optional[bool] = Field(
        default=None, serialization_alias="useUltraStealth"
    )


class CaptchaEvaluationPageResult(BaseModel):
    """
    Result of manually evaluating captchas on a single page target.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    url: str = Field(alias="url")
    target_id: Optional[str] = Field(default=None, alias="targetId")
    iterations_run: int = Field(alias="iterationsRun")
    solved: bool = Field(alias="solved")
    solved_captchas: List[CaptchaEvaluationType] = Field(alias="solvedCaptchas")
    checked_captchas: List[CaptchaEvaluationType] = Field(alias="checkedCaptchas")
    captcha_solved_counts: Dict[str, int] = Field(alias="captchaSolvedCounts")
    last_solve_time: Dict[str, float] = Field(alias="lastSolveTime")


class CaptchaEvaluationResponse(BaseModel):
    """
    Response from manually evaluating captchas in a running session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    success: bool = Field(alias="success")
    captcha: Optional[CaptchaEvaluationType] = Field(default=None, alias="captcha")
    iterations_requested: int = Field(alias="iterationsRequested")
    iterations_run: int = Field(alias="iterationsRun")
    solved: bool = Field(alias="solved")
    solved_captchas: List[CaptchaEvaluationType] = Field(alias="solvedCaptchas")
    pages: List[CaptchaEvaluationPageResult] = Field(alias="pages")


class StartSessionFromSnapshotParams(BaseModel):
    """
    Snapshot selector for restoring a browser session at creation time.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    snapshot_id: str = Field(serialization_alias="snapshotId")


class WebBotAuthParams(BaseModel):
    """
    Limits Web Bot Auth signing to some hosts.
    """

    # An unknown key (such as "onlyDomains") is an error rather than dropped:
    # dropping it would sign requests to every host.
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    only_domains: Optional[List[str]] = Field(
        default=None, serialization_alias="onlyDomains"
    )
    """Sign only requests to these hostnames (e.g. "example.com") and their
    subdomains. No scheme, port or path; at most 50.
    """


class ProxyRoute(BaseModel):
    """
    Sends traffic for matching hosts through the session's proxy or straight out.
    """

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    match: Union[str, List[str]]
    """A hostname, "*.example.com" (subdomains, not example.com itself) or "*"
    (every host), or a list of them.
    """
    proxy: Literal["direct", "default"]
    """Where the traffic goes: "direct" sends it straight out of the browser's
    machine, and "default" sends it through the session's proxy.
    """


class CreateSessionParams(BaseModel):
    """
    Parameters for creating a new browser session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    enable_web_mcp: Optional[bool] = Field(
        default=None, serialization_alias="enableWebMcp"
    )
    web_bot_auth: Optional[Union[bool, WebBotAuthParams]] = Field(
        default=None, serialization_alias="webBotAuth"
    )
    """Sign the session's requests with Web Bot Auth so websites can verify they
    come from Hyperbrowser. Pass WebBotAuthParams(only_domains=[...]) to sign only
    for those hosts. Requires Web Bot Auth to be enabled for your team; works for
    sessions and agent tasks, and cannot be combined with use_ultra_stealth or
    start_from_snapshot.
    """
    proxy_routes: Optional[List[ProxyRoute]] = Field(
        default=None, serialization_alias="proxyRoutes"
    )
    """Choose, per host, whether the session's traffic goes through its proxy or
    straight out. The first route that matches a host decides; hosts that no
    route matches use the proxy. Requires use_proxy and proxy routes to be
    enabled for your team, only applies when creating a session, and cannot be
    combined with allow_internet_access=False, allow_out or deny_out.
    """

    use_ultra_stealth: bool = Field(
        default=False, serialization_alias="useUltraStealth"
    )
    use_stealth: bool = Field(default=False, serialization_alias="useStealth")
    use_proxy: bool = Field(default=False, serialization_alias="useProxy")
    proxy_server: Optional[str] = Field(default=None, serialization_alias="proxyServer")
    proxy_server_password: Optional[str] = Field(
        default=None, serialization_alias="proxyServerPassword"
    )
    proxy_server_username: Optional[str] = Field(
        default=None, serialization_alias="proxyServerUsername"
    )
    proxy_country: Optional[Country] = Field(
        default=None, serialization_alias="proxyCountry"
    )
    proxy_state: Optional[State] = Field(default=None, serialization_alias="proxyState")
    proxy_city: Optional[str] = Field(default=None, serialization_alias="proxyCity")
    operating_systems: Optional[List[OperatingSystem]] = Field(
        default=None, serialization_alias="operatingSystems"
    )
    device: Optional[List[Literal["desktop", "mobile"]]] = Field(default=None)
    platform: Optional[List[Platform]] = Field(default=None)
    locales: List[ISO639_1] = Field(default=["en"])
    screen: Optional[ScreenConfig] = Field(default=None)
    solve_captchas: bool = Field(default=False, serialization_alias="solveCaptchas")
    solver_type: Optional[CaptchaSolverType] = Field(
        default=None, serialization_alias="solverType"
    )
    adblock: bool = Field(default=False, serialization_alias="adblock")
    trackers: bool = Field(default=False, serialization_alias="trackers")
    annoyances: bool = Field(default=False, serialization_alias="annoyances")
    enable_web_recording: Optional[bool] = Field(
        default=None, serialization_alias="enableWebRecording"
    )
    enable_video_web_recording: Optional[bool] = Field(
        default=None, serialization_alias="enableVideoWebRecording"
    )
    # Adds the browser's sound to the whole-session video. Needs
    # enable_video_web_recording, and audio must be enabled for your team.
    video_recording_audio: Optional[bool] = Field(
        default=None, serialization_alias="videoRecordingAudio"
    )
    enable_log_capture: Optional[bool] = Field(
        default=None, serialization_alias="enableLogCapture"
    )
    profile: Optional[CreateSessionProfile] = Field(default=None)
    extension_ids: Optional[List[str]] = Field(
        default=None, serialization_alias="extensionIds"
    )
    static_ip_id: Optional[str] = Field(default=None, serialization_alias="staticIpId")
    accept_cookies: Optional[bool] = Field(
        default=None, serialization_alias="acceptCookies"
    )
    url_blocklist: Optional[List[str]] = Field(
        default=None, serialization_alias="urlBlocklist"
    )
    browser_args: Optional[List[str]] = Field(
        default=None, serialization_alias="browserArgs"
    )
    disabled_external_protocols: Optional[List[str]] = Field(
        default=None, serialization_alias="disabledExternalProtocols"
    )
    save_downloads: Optional[bool] = Field(
        default=None, serialization_alias="saveDownloads"
    )
    image_captcha_params: Optional[List[ImageCaptchaParam]] = Field(
        default=None, serialization_alias="imageCaptchaParams"
    )
    timeout_minutes: Optional[int] = Field(
        default=None, serialization_alias="timeoutMinutes"
    )
    allow_internet_access: Optional[bool] = Field(
        default=None, serialization_alias="allowInternetAccess"
    )
    allow_out: Optional[List[str]] = Field(default=None, serialization_alias="allowOut")
    deny_out: Optional[List[str]] = Field(default=None, serialization_alias="denyOut")
    enable_window_manager: Optional[bool] = Field(
        default=None, serialization_alias="enableWindowManager"
    )
    enable_window_manager_taskbar: Optional[bool] = Field(
        default=None, serialization_alias="enableWindowManagerTaskbar"
    )
    region: Optional[SessionRegion] = Field(default=None, serialization_alias="region")
    view_only_live_view: Optional[bool] = Field(
        default=None, serialization_alias="viewOnlyLiveView"
    )
    allow_on_geolocation_prompt: Optional[bool] = Field(
        default=None, serialization_alias="allowOnGeolocationPrompt"
    )
    disable_password_manager: Optional[bool] = Field(
        default=None, serialization_alias="disablePasswordManager"
    )
    enable_always_open_pdf_externally: Optional[bool] = Field(
        default=None, serialization_alias="enableAlwaysOpenPdfExternally"
    )
    append_timestamp_to_downloads: Optional[bool] = Field(
        default=None, serialization_alias="appendTimestampToDownloads"
    )
    show_scrollbars: Optional[bool] = Field(
        default=None, serialization_alias="showScrollbars"
    )
    live_view_ttl_seconds: Optional[int] = Field(
        default=None, serialization_alias="liveViewTtlSeconds"
    )
    replace_native_elements: Optional[bool] = Field(
        default=None,
        serialization_alias="replaceNativeElements",
    )
    """This option replaces native elements (say for dropdowns) with a custom dropdown.
    Use this option with caution, as this may cause unusual behavior in the browser.
    """
    disable_post_quantum_key_agreement: Optional[bool] = Field(
        default=None, serialization_alias="disablePostQuantumKeyAgreement"
    )
    disable_software_webgl: Optional[bool] = Field(
        default=None, serialization_alias="disableSoftwareWebGL"
    )
    enable_webgl_fingerprinting: Optional[bool] = Field(
        default=None, serialization_alias="enableWebglFingerprinting"
    )
    """Deprecated and discontinued: WebGL fingerprinting was removed from the
    browser and the server ignores this option. Kept so existing code that
    sets or reads it keeps working."""
    browser_memory_size: Optional[BrowserMemorySize] = Field(
        default=None, serialization_alias="browserMemorySize"
    )
    start_from_snapshot: Optional[StartSessionFromSnapshotParams] = Field(
        default=None,
        serialization_alias="startFromSnapshot",
    )
    credentials: Optional[List[SessionCredentialInput]] = Field(
        default=None, serialization_alias="credentials"
    )
    """Up to 20 secrets (by name, or ``{"secret": name}``), vaults
    (``{"vault": name}``) or op_token secrets (``{"one_password": name}``)
    that ``sessions.credentials.fill()`` may type into this session's pages.
    A vault attaches the secrets its entries hold now; an op_token lets fills
    type the 1Password fields it can read. Secrets need allowed origins to be
    filled, and can only be attached when the session is created."""


class GetActiveSessionsCountResponse(BaseModel):
    """
    Response containing the active sessions count.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    active_sessions_count: int = Field(alias="activeSessionsCount")


class CreateSessionSnapshotResponse(BaseModel):
    """
    Response from creating a restorable snapshot of a browser session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    snapshot_name: str = Field(alias="snapshotName")
    snapshot_id: str = Field(alias="snapshotId")
    namespace: str
    status: str
    uploaded: bool
    ready: bool
    image_name: str = Field(alias="imageName")
    image_id: str = Field(alias="imageId")
    image_namespace: str = Field(alias="imageNamespace")


class SessionRecording(BaseModel):
    """
    Model for session recording data.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    type: int
    data: Any
    timestamp: int
    delay: Optional[int] = None


class GetSessionRecordingUrlResponse(BaseModel):
    """
    Response containing the signed URL for the session recording.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    status: RecordingStatus = Field(alias="status")
    recording_url: Optional[str] = Field(default=None, alias="recordingUrl")
    error: Optional[str] = Field(default=None, alias="error")


class GetSessionVideoRecordingUrlResponse(BaseModel):
    """
    Response containing the signed URL for the session video recording.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    status: RecordingStatus = Field(alias="status")
    recording_url: Optional[str] = Field(default=None, alias="recordingUrl")
    error: Optional[str] = Field(default=None, alias="error")


class GetSessionDownloadsUrlResponse(BaseModel):
    """
    Response containing the signed URL for the session downloads.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    status: DownloadsStatus = Field(alias="status")
    downloads_url: Optional[str] = Field(default=None, alias="downloadsUrl")
    error: Optional[str] = Field(default=None, alias="error")


class UploadFileResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    message: str = Field(alias="message")
    file_path: Optional[str] = Field(default=None, alias="filePath")
    file_name: Optional[str] = Field(default=None, alias="fileName")
    original_name: Optional[str] = Field(default=None, alias="originalName")


class UpdateSessionSolveCaptchasParams(BaseModel):
    """
    Parameters for starting automatic captcha solving in a running session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    solver_type: Optional[CaptchaSolverType] = Field(
        default=None,
        serialization_alias="solverType",
    )


class UpdateSessionSolveCaptchasResponse(BasicResponse):
    """
    Response from updating automatic captcha solving in a running session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    solve_captchas: Optional[bool] = Field(default=None, alias="solveCaptchas")
    session_id: Optional[str] = Field(default=None, alias="sessionId")
    telemetry_ready: Optional[bool] = Field(default=None, alias="telemetryReady")


class SessionEventLog(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    id: str = Field(alias="id")
    session_id: str = Field(alias="sessionId")
    target_id: Optional[str] = Field(alias="targetId")
    page_url: Optional[str] = Field(alias="pageUrl")
    team_id: str = Field(alias="teamId")
    type: SessionEventLogType = Field(alias="type")
    metadata: Dict[str, Any] = Field(alias="metadata")
    timestamp: int = Field(alias="timestamp")


class SessionEventLogListParams(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    page: Optional[int] = Field(default=None, serialization_alias="page")
    limit: Optional[int] = Field(default=None, serialization_alias="limit")
    start_timestamp: Optional[int] = Field(
        default=None, serialization_alias="startTimestamp"
    )
    end_timestamp: Optional[int] = Field(
        default=None, serialization_alias="endTimestamp"
    )
    target_id: Optional[str] = Field(default=None, serialization_alias="targetId")
    types: Optional[List[SessionEventLogType]] = Field(
        default=None, serialization_alias="types"
    )


class SessionEventLogListResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_alias=True,
    )

    data: List[SessionEventLog] = Field(alias="data")
    total_count: int = Field(alias="totalCount")
    page: int = Field(alias="page")
    per_page: int = Field(alias="perPage")


class StartVideoRecordingParams(BaseModel):
    """
    How to record part of a session.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    name: Optional[str] = Field(default=None, serialization_alias="name")
    frame_rate: Optional[int] = Field(default=None, serialization_alias="frameRate")
    max_duration_seconds: Optional[int] = Field(
        default=None, serialization_alias="maxDurationSeconds"
    )
    mark_agent_steps: Optional[bool] = Field(
        default=None, serialization_alias="markAgentSteps"
    )
    # Audio must be enabled for your team, or starting fails with the code
    # audio_unavailable.
    record_audio: Optional[bool] = Field(
        default=None, serialization_alias="recordAudio"
    )


class AddVideoRecordingMarkerParams(BaseModel):
    """
    A name for this moment of a running recording.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    name: str = Field(serialization_alias="name")


class VideoRecordingMarker(BaseModel):
    """
    A named moment in a recording. `offset_ms` is its position in the video.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    id: str = Field(alias="id")
    name: str = Field(alias="name")
    offset_ms: int = Field(alias="offsetMs")
    created_at: datetime = Field(alias="createdAt")


class VideoRecording(BaseModel):
    """
    A video of the whole session (scope "session"), or of a part of it that was
    started during the session (scope "on_demand").
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    id: str = Field(alias="id")
    session_id: str = Field(alias="sessionId")
    name: Optional[str] = Field(default=None, alias="name")
    scope: Literal["on_demand", "session"] = Field(alias="scope")
    status: VideoRecordingStatus = Field(alias="status")
    frame_rate: int = Field(alias="frameRate")
    max_duration_seconds: Optional[int] = Field(
        default=None, alias="maxDurationSeconds"
    )
    record_audio: bool = Field(default=False, alias="recordAudio")
    started_at: Optional[datetime] = Field(default=None, alias="startedAt")
    stopped_at: Optional[datetime] = Field(default=None, alias="stoppedAt")
    stop_reason: Optional[VideoRecordingStopReason] = Field(
        default=None, alias="stopReason"
    )
    duration_ms: Optional[int] = Field(default=None, alias="durationMs")
    size_bytes: Optional[int] = Field(default=None, alias="sizeBytes")
    # A temporary link to the MP4, once completed.
    recording_url: Optional[str] = Field(default=None, alias="recordingUrl")
    error: Optional[str] = Field(default=None, alias="error")
    error_code: Optional[str] = Field(default=None, alias="errorCode")
    # In the order they appear in the video.
    markers: List[VideoRecordingMarker] = Field(alias="markers")


class ListVideoRecordingsResponse(BaseModel):
    """
    A session's recordings, newest first.
    """

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    recordings: List[VideoRecording] = Field(alias="recordings")
