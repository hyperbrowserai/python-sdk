from datetime import datetime, timezone
from typing import Callable, Dict, List, Literal, Optional, Union

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ._parsers import _parse_optional_int
from .consts import SessionRegion
from .secret import (
    OnePasswordSource,
    SandboxResolvedSecret,
    SecretReference,
    normalize_secret_references,
)
from .session import SessionLaunchState, SessionStatus
from .vault import VaultReference

SandboxStatus = Literal["provisioning", "active", "closed", "error", "close-error"]
SandboxGpuType = Literal[
    "L4",
    "A10G",
    "L40S",
    "L40",
    "H100",
    "H200",
    "B200",
    "B300",
    "A100-40GB",
    "A100-80GB",
    "RTX-PRO-6000",
]
SandboxRuntimeClass = Literal["firecracker", "gvisor-cpu"]
SandboxRegion = Literal[
    "us-central",
    "asia-south",
    "us-dev",
    "europe-west",
    "us-west",
    "us-east",
    "us",
]
# What the API returns. It can add regions between SDK releases, and one sandbox in
# a new region must not make the whole list unreadable.
ReturnedSandboxRegion = Union[SandboxRegion, str]
SandboxProcessStatus = Literal[
    "queued",
    "running",
    "exited",
    "failed",
    "killed",
    "timed_out",
]
SandboxSnapshotStatus = Literal["creating", "created", "failed"]
SandboxFileType = Literal["file", "dir"]
SandboxFileEncoding = Literal["utf8", "base64"]
SandboxFileReadFormat = Literal["text", "bytes", "blob", "stream"]
SandboxFileWatchRoute = Literal["ws", "stream"]
SandboxFileSystemEventType = Literal["chmod", "create", "remove", "rename", "write"]
SandboxVolumeMountType = Literal["rw", "ro"]
SandboxImageBuildInputFormat = Literal[
    "rootfs_export_tar_gz",
    "dockerfile_context_tar_gz",
    "dockerfile_context_manifest_v1",
    "docker_image_manifest_v1",
]
SandboxImageBuildSourcePlatform = Literal["linux/amd64"]
SandboxImageBuildStatus = Literal[
    "awaiting_upload",
    "upload_verified",
    "dispatching",
    "building",
    "verifying",
    "completed",
    "failed",
    "canceled",
]


def _parse_optional_datetime(value):
    if value in (None, ""):
        return None
    return value


def _parse_optional_datetime_from_millis(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc)
    return value


class SandboxBaseModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class SandboxRuntimeTarget(SandboxBaseModel):
    transport: Literal["regional_proxy"]
    host: str
    base_url: str = Field(alias="baseUrl")


class SandboxExposeParams(SandboxBaseModel):
    port: int
    auth: Optional[bool] = None


class SandboxExposeResult(SandboxBaseModel):
    port: int
    auth: bool
    url: str
    browser_url: Optional[str] = Field(default=None, alias="browserUrl")
    browser_url_expires_at: Optional[datetime] = Field(
        default=None,
        alias="browserUrlExpiresAt",
    )

    @field_validator("browser_url_expires_at", mode="before")
    @classmethod
    def parse_browser_url_expires_at(cls, value):
        return _parse_optional_datetime(value)


class SandboxUnexposeResult(SandboxBaseModel):
    port: int
    exposed: bool


class SandboxVolumeMount(SandboxBaseModel):
    id: str
    type: Optional[SandboxVolumeMountType] = None
    shared: Optional[bool] = None


class SandboxNetworkPolicy(SandboxBaseModel):
    allow_internet_access: Optional[bool] = Field(
        default=None,
        alias="allowInternetAccess",
    )
    allow_out: List[str] = Field(default_factory=list, alias="allowOut")
    deny_out: List[str] = Field(default_factory=list, alias="denyOut")


SandboxOnTimeout = Literal["kill", "pause"]


class SandboxTimeoutUpdateParams(SandboxBaseModel):
    duration_minutes: Optional[int] = Field(
        default=None, serialization_alias="durationMinutes"
    )
    timeout_minutes: Optional[int] = Field(
        default=None, serialization_alias="timeoutMinutes"
    )
    idle_timeout_minutes: Optional[int] = Field(
        default=None, serialization_alias="idleTimeoutMinutes"
    )


class SandboxTimeoutUpdateResult(SandboxBaseModel):
    success: bool
    id: str
    timeout_minutes: Optional[int] = Field(default=None, alias="timeoutMinutes")
    expires_at: Optional[int] = Field(default=None, alias="expiresAt")
    idle_timeout_minutes: Optional[int] = Field(
        default=None, alias="idleTimeoutMinutes"
    )
    last_activity_at: Optional[int] = Field(default=None, alias="lastActivityAt")


class SandboxKeepaliveResult(SandboxBaseModel):
    success: bool
    id: str
    last_activity_at: Optional[int] = Field(default=None, alias="lastActivityAt")
    idle_timeout_minutes: Optional[int] = Field(
        default=None, alias="idleTimeoutMinutes"
    )
    idle_expires_at: Optional[int] = Field(default=None, alias="idleExpiresAt")
    expires_at: Optional[int] = Field(default=None, alias="expiresAt")


class SandboxPauseResult(SandboxBaseModel):
    success: bool
    id: str
    snapshot_id: str = Field(alias="snapshotId")
    snapshot_name: str = Field(alias="snapshotName")
    status: str


class SandboxResumeParams(SandboxBaseModel):
    timeout_minutes: Optional[int] = Field(
        default=None, serialization_alias="timeoutMinutes"
    )
    idle_timeout_minutes: Optional[int] = Field(
        default=None, serialization_alias="idleTimeoutMinutes"
    )
    on_timeout: Optional[SandboxOnTimeout] = Field(
        default=None, serialization_alias="onTimeout"
    )


class SandboxNetworkUpdateResult(SandboxBaseModel):
    network: SandboxNetworkPolicy


class SandboxCapabilities(SandboxBaseModel):
    commands: bool
    files: bool
    pty: bool
    gpu: Optional[bool] = None
    snapshots: Optional[bool] = None
    volumes: Optional[bool] = None
    exposed_ports: Optional[bool] = Field(default=None, alias="exposedPorts")
    internet_access: Optional[bool] = Field(default=None, alias="internetAccess")
    network_filtering: bool = Field(default=False, alias="networkFiltering")
    live_network_updates: bool = Field(default=False, alias="liveNetworkUpdates")
    writable_storage: Optional[str] = Field(default=None, alias="writableStorage")


class Sandbox(SandboxBaseModel):
    runtime_class: Optional[str] = Field(default=None, alias="runtimeClass")
    gpu_type: Optional[SandboxGpuType] = Field(default=None, alias="gpuType")
    gpu_count: Optional[int] = Field(default=None, alias="gpuCount")
    preempt: Optional[bool] = None
    capabilities: Optional[SandboxCapabilities] = None
    recording_enabled: Optional[bool] = Field(default=None, alias="recordingEnabled")
    id: str
    team_id: str = Field(alias="teamId")
    status: SandboxStatus
    end_time: Optional[int] = Field(default=None, alias="endTime")
    start_time: Optional[int] = Field(default=None, alias="startTime")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    close_reason: Optional[str] = Field(default=None, alias="closeReason")
    data_consumed: Optional[int] = Field(default=None, alias="dataConsumed")
    proxy_data_consumed: Optional[int] = Field(default=None, alias="proxyDataConsumed")
    usage_type: Optional[str] = Field(default=None, alias="usageType")
    job_id: Optional[str] = Field(default=None, alias="jobId")
    launch_state: Optional[SessionLaunchState] = Field(
        default=None, alias="launchState"
    )
    credits_used: Optional[float] = Field(default=None, alias="creditsUsed")
    region: ReturnedSandboxRegion
    session_url: str = Field(alias="sessionUrl")
    duration: int
    proxy_bytes_used: Optional[int] = Field(default=None, alias="proxyBytesUsed")
    cpu: Optional[int] = Field(default=None, alias="vcpus")
    memory_mib: Optional[int] = Field(default=None, alias="memMiB")
    disk_mib: Optional[int] = Field(default=None, alias="diskSizeMiB")
    timeout_minutes: Optional[int] = Field(default=None, alias="timeoutMinutes")
    expires_at: Optional[int] = Field(default=None, alias="expiresAt")
    idle_timeout_minutes: Optional[int] = Field(
        default=None, alias="idleTimeoutMinutes"
    )
    on_timeout: Optional[SandboxOnTimeout] = Field(default=None, alias="onTimeout")
    paused_snapshot_id: Optional[str] = Field(default=None, alias="pausedSnapshotId")
    runtime: Optional[SandboxRuntimeTarget]
    exposed_ports: List[SandboxExposeResult] = Field(
        default_factory=list,
        alias="exposedPorts",
    )
    network: Optional[SandboxNetworkPolicy] = None
    # Secrets were delivered into the sandbox, or it was restored from a
    # snapshot that may hold them.
    contains_secrets: bool = Field(default=False, alias="containsSecrets")

    @field_validator(
        "end_time",
        "start_time",
        "data_consumed",
        "proxy_data_consumed",
        "proxy_bytes_used",
        "cpu",
        "memory_mib",
        "disk_mib",
        "timeout_minutes",
        "expires_at",
        "idle_timeout_minutes",
        mode="before",
    )
    @classmethod
    def parse_optional_int_fields(cls, value):
        return _parse_optional_int(value)


class SandboxDetail(Sandbox):
    token: Optional[str] = None
    token_expires_at: Optional[datetime] = Field(default=None, alias="tokenExpiresAt")
    # On a create with ``secrets`` or ``vault``: what each variable of the
    # startup command received. Never values.
    startup_secrets: Optional[List[SandboxResolvedSecret]] = Field(
        default=None, alias="startupSecrets"
    )

    @field_validator("token_expires_at", mode="before")
    @classmethod
    def parse_token_expires_at(cls, value):
        return _parse_optional_datetime(value)


class SandboxRuntimeSession(SandboxBaseModel):
    sandbox_id: str = Field(alias="sandboxId")
    status: SandboxStatus
    region: ReturnedSandboxRegion
    token: str
    token_expires_at: Optional[datetime] = Field(default=None, alias="tokenExpiresAt")
    runtime: SandboxRuntimeTarget

    @field_validator("token_expires_at", mode="before")
    @classmethod
    def parse_token_expires_at(cls, value):
        return _parse_optional_datetime(value)


class SessionRuntimeDetail(SandboxBaseModel):
    """
    Runtime connection metadata returned by ``GET /api/sandbox/:id`` for an
    eligible VM-backed browser session.
    """

    id: str
    status: SessionStatus
    region: Optional[SessionRegion] = None
    session_url: Optional[str] = Field(default=None, alias="sessionUrl")
    runtime: Optional[SandboxRuntimeTarget] = None
    token: Optional[str] = None
    token_expires_at: Optional[datetime] = Field(default=None, alias="tokenExpiresAt")

    @field_validator("token_expires_at", mode="before")
    @classmethod
    def parse_token_expires_at(cls, value):
        return _parse_optional_datetime(value)


class _SandboxLaunchCommonParams(SandboxBaseModel):
    region: Optional[SandboxRegion] = None
    enable_recording: Optional[bool] = Field(
        default=None, serialization_alias="enableRecording"
    )
    exposed_ports: Optional[List[SandboxExposeParams]] = Field(
        default=None,
        serialization_alias="exposedPorts",
    )
    mounts: Optional[Dict[str, SandboxVolumeMount]] = Field(
        default=None,
        serialization_alias="mounts",
    )
    timeout_minutes: Optional[int] = Field(
        default=None, serialization_alias="timeoutMinutes"
    )
    idle_timeout_minutes: Optional[int] = Field(
        default=None, serialization_alias="idleTimeoutMinutes"
    )
    on_timeout: Optional[SandboxOnTimeout] = Field(
        default=None, serialization_alias="onTimeout"
    )
    allow_internet_access: Optional[bool] = Field(
        default=None,
        serialization_alias="allowInternetAccess",
    )
    allow_out: Optional[List[str]] = Field(default=None, serialization_alias="allowOut")
    deny_out: Optional[List[str]] = Field(default=None, serialization_alias="denyOut")


class CreateSandboxParams(_SandboxLaunchCommonParams):
    runtime_class: Optional[SandboxRuntimeClass] = Field(
        default=None, serialization_alias="runtimeClass"
    )
    gpu: Optional[SandboxGpuType] = None
    gpu_count: Optional[int] = Field(
        default=None, ge=1, le=8, strict=True, serialization_alias="gpuCount"
    )
    preempt: Optional[bool] = Field(default=None, strict=True)
    snapshot_name: Optional[str] = Field(
        default=None, serialization_alias="snapshotName"
    )
    snapshot_id: Optional[str] = Field(default=None, serialization_alias="snapshotId")
    image_name: Optional[str] = Field(default=None, serialization_alias="imageName")
    image_id: Optional[str] = Field(default=None, serialization_alias="imageId")
    cpu: Optional[int] = Field(default=None, ge=1, serialization_alias="vcpus")
    memory_mib: Optional[int] = Field(default=None, ge=1, serialization_alias="memMiB")
    disk_mib: Optional[int] = Field(
        default=None, ge=1, serialization_alias="diskSizeMiB"
    )
    # Environment variable name to secret, delivered to the image's startup
    # command only.
    secrets: Optional[Dict[str, SecretReference]] = None
    # A vault, by name, whose entries are delivered to the startup command;
    # ``secrets`` are merged over it. A vault with customer-protected entries
    # is passed as the reference ``vaults.unwrap()`` returns.
    vault: Optional[Union[str, VaultReference]] = None
    # Fields of a 1Password vault, delivered to the startup command. A
    # variable here may not also come from ``vault`` or ``secrets``.
    one_password: Optional[OnePasswordSource] = Field(
        default=None, serialization_alias="onePassword"
    )

    @field_validator("secrets", mode="before")
    @classmethod
    def normalize_secrets(cls, value):
        return normalize_secret_references(value)

    @model_validator(mode="after")
    def validate_launch_source(self):
        if self.gpu is None:
            if self.gpu_count is not None or self.preempt is not None:
                raise ValueError("gpu_count and preempt require gpu")
            if self.runtime_class == "gvisor-cpu":
                raise ValueError("runtime_class gvisor-cpu requires gpu")
        else:
            if self.runtime_class == "firecracker":
                raise ValueError("GPU sandboxes require runtime_class gvisor-cpu")
            if self.region not in (None, "us"):
                raise ValueError("GPU sandboxes require region us")
            if not self.image_name or self.snapshot_name or self.mounts:
                raise ValueError(
                    "GPU sandboxes require an image and do not support snapshots or volumes"
                )
            if self.secrets or self.vault is not None or self.one_password is not None:
                raise ValueError("GPU sandboxes do not support startup secrets")
            if (
                self.disk_mib is not None
                and not 12 * 1024 <= self.disk_mib <= 512 * 1024
            ):
                raise ValueError("GPU disk_mib must be between 12288 and 524288 MiB")
        if self.snapshot_id and not self.snapshot_name:
            raise ValueError("snapshot_id requires snapshot_name")
        if self.image_id and not self.image_name:
            raise ValueError("image_id requires image_name")
        source_count = sum(
            bool(value) for value in [self.snapshot_name, self.image_name]
        )
        if source_count != 1:
            raise ValueError(
                "Provide exactly one start source: snapshot_name or image_name"
            )
        if self.snapshot_name and any(
            value is not None for value in (self.cpu, self.memory_mib, self.disk_mib)
        ):
            raise ValueError(
                "cpu, memory_mib, and disk_mib are only supported for image launches"
            )
        if self.snapshot_name and (
            self.secrets or self.vault is not None or self.one_password is not None
        ):
            raise ValueError(
                "secrets, vault and one_password are only supported for image "
                "launches; snapshots don't run a startup command"
            )
        return self


class StartSandboxFromSnapshotParams(_SandboxLaunchCommonParams):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    snapshot_name: str = Field(min_length=1, serialization_alias="snapshotName")
    snapshot_id: Optional[str] = Field(default=None, serialization_alias="snapshotId")


class SandboxListParams(SandboxBaseModel):
    status: Optional[SessionStatus] = Field(default=None, exclude=None)
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=10, ge=1)
    start: Optional[int] = None
    end: Optional[int] = None
    search: Optional[str] = None


class SandboxListResponse(SandboxBaseModel):
    sandboxes: List[Sandbox]
    total_count: int = Field(alias="totalCount")
    page: int
    per_page: int = Field(alias="perPage")


class SandboxImageInit(SandboxBaseModel):
    env: Optional[Dict[str, str]] = None
    command: Optional[str] = None
    args: Optional[List[str]] = None
    working_dir: Optional[str] = Field(default=None, alias="workingDir")


class SandboxImageListParams(SandboxBaseModel):
    page: Optional[int] = Field(default=None, ge=1)
    limit: Optional[int] = Field(default=None, ge=1, le=100)
    search: Optional[str] = None
    sources: Optional[List[str]] = Field(default=None, serialization_alias="source")


class SandboxImageSummary(SandboxBaseModel):
    id: str
    image_name: str = Field(alias="imageName")
    namespace: str
    source: Optional[str] = None
    image_init: Optional[SandboxImageInit] = Field(default=None, alias="imageInit")
    uploaded: bool
    ready: Optional[bool] = None
    gpu_image_ready: Optional[bool] = Field(default=None, alias="gpuImageReady")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class SandboxImageListResponse(SandboxBaseModel):
    images: List[SandboxImageSummary]
    total_count: Optional[int] = Field(default=None, alias="totalCount")
    page: Optional[int] = None
    per_page: Optional[int] = Field(default=None, alias="perPage")


class SandboxSnapshotSummary(SandboxBaseModel):
    id: str
    snapshot_name: str = Field(alias="snapshotName")
    namespace: str
    image_namespace: str = Field(alias="imageNamespace")
    image_name: str = Field(alias="imageName")
    image_id: str = Field(alias="imageId")
    status: SandboxSnapshotStatus
    vcpus: Optional[int] = None
    mem_mib: Optional[int] = Field(default=None, alias="memMiB")
    disk_size_mib: Optional[int] = Field(default=None, alias="diskSizeMiB")
    compatibility_tag: Optional[str] = Field(default=None, alias="compatibilityTag")
    metadata: Dict[str, object]
    uploaded: bool
    # The snapshot's memory may hold secrets.
    contains_secrets: bool = Field(default=False, alias="containsSecrets")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class SandboxSnapshotListParams(SandboxBaseModel):
    status: Optional[Union[SandboxSnapshotStatus, List[SandboxSnapshotStatus]]] = Field(
        default=None,
        exclude=None,
    )
    limit: Optional[int] = Field(default=None, ge=1, le=100)
    image_name: Optional[str] = Field(default=None, serialization_alias="imageName")
    search: Optional[str] = None
    page: Optional[int] = Field(default=None, ge=1)


class SandboxSnapshotListResponse(SandboxBaseModel):
    snapshots: List[SandboxSnapshotSummary]
    total_count: Optional[int] = Field(default=None, alias="totalCount")
    page: Optional[int] = None
    per_page: Optional[int] = Field(default=None, alias="perPage")


class SandboxSnapshotDeleteResult(SandboxBaseModel):
    deleted: bool


class SandboxImageDeleteResult(SandboxBaseModel):
    deleted: bool
    id: Optional[str] = None
    image_name: Optional[str] = Field(default=None, alias="imageName")
    uploaded: Optional[bool] = None


class SandboxMemorySnapshotParams(SandboxBaseModel):
    snapshot_name: Optional[str] = Field(
        default=None, serialization_alias="snapshotName"
    )


class SandboxMemorySnapshotResult(SandboxBaseModel):
    snapshot_name: str = Field(alias="snapshotName")
    snapshot_id: str = Field(alias="snapshotId")
    namespace: str
    status: str
    image_name: str = Field(alias="imageName")
    image_id: str = Field(alias="imageId")
    image_namespace: str = Field(alias="imageNamespace")


class SandboxBuildContextBundle(SandboxBaseModel):
    sha256: str
    size_bytes: int = Field(serialization_alias="sizeBytes")
    uncompressed_size_bytes: int = Field(serialization_alias="uncompressedSizeBytes")
    entry_count: int = Field(serialization_alias="entryCount")


class SandboxBuildContextManifest(SandboxBaseModel):
    version: Literal[1] = 1
    dockerfile_path: str = Field(serialization_alias="dockerfilePath")
    context_mode: Literal["sparse", "full"] = Field(serialization_alias="contextMode")
    fallback_reason: Optional[str] = Field(
        default=None,
        serialization_alias="fallbackReason",
    )
    bundles: List[SandboxBuildContextBundle]


class SandboxDockerImageConfig(SandboxBaseModel):
    sha256: str
    size_bytes: int = Field(serialization_alias="sizeBytes")
    data_base64: str = Field(serialization_alias="dataBase64")


class SandboxDockerImageLayer(SandboxBaseModel):
    sha256: str
    size_bytes: int = Field(serialization_alias="sizeBytes")


class SandboxDockerImageManifest(SandboxBaseModel):
    version: Literal[1] = 1
    image_digest: str = Field(serialization_alias="imageDigest")
    descriptor: Optional[SandboxDockerImageConfig] = None
    config: SandboxDockerImageConfig
    layers: List[SandboxDockerImageLayer]


class CreateSandboxImageBuildParams(SandboxBaseModel):
    enable_gpu_builds: Optional[bool] = Field(
        default=None, serialization_alias="enableGPUBuilds"
    )
    image_name: str = Field(serialization_alias="imageName")
    input_sha256: str = Field(serialization_alias="inputSha256")
    input_size_bytes: int = Field(serialization_alias="inputSizeBytes")
    builder_cpus: Optional[int] = Field(default=None, ge=1, serialization_alias="vcpus")
    builder_memory_mib: Optional[int] = Field(
        default=None, ge=1, serialization_alias="memMiB"
    )
    builder_scratch_mib: Optional[int] = Field(
        default=None, ge=1, serialization_alias="scratchMiB"
    )
    input_format: Optional[SandboxImageBuildInputFormat] = Field(
        default=None,
        serialization_alias="inputFormat",
    )
    source_platform: Optional[SandboxImageBuildSourcePlatform] = Field(
        default=None,
        serialization_alias="sourcePlatform",
    )
    image_config_user: Optional[str] = Field(
        default=None,
        serialization_alias="imageConfigUser",
    )
    image_init: Optional[SandboxImageInit] = Field(
        default=None,
        serialization_alias="imageInit",
    )
    dockerfile_path: Optional[str] = Field(
        default=None,
        serialization_alias="dockerfilePath",
    )
    context_manifest: Optional[SandboxBuildContextManifest] = Field(
        default=None,
        serialization_alias="contextManifest",
    )
    docker_image_manifest: Optional[SandboxDockerImageManifest] = Field(
        default=None,
        serialization_alias="dockerImageManifest",
    )

    @model_validator(mode="after")
    def validate_gpu_build(self):
        if self.enable_gpu_builds and self.input_format not in (
            "dockerfile_context_tar_gz",
            "dockerfile_context_manifest_v1",
        ):
            raise ValueError("GPU image builds require a remote Dockerfile context")
        return self


class ReuseSandboxDockerImageParams(SandboxBaseModel):
    image_name: str = Field(serialization_alias="imageName")
    source_image_digest: str = Field(serialization_alias="sourceImageDigest")
    source_platform: Optional[SandboxImageBuildSourcePlatform] = Field(
        default=None,
        serialization_alias="sourcePlatform",
    )
    image_config_user: Optional[str] = Field(
        default=None,
        serialization_alias="imageConfigUser",
    )
    image_init: Optional[SandboxImageInit] = Field(
        default=None,
        serialization_alias="imageInit",
    )


class CompleteSandboxImageBuildParams(SandboxBaseModel):
    input_sha256: str = Field(serialization_alias="inputSha256")
    input_size_bytes: int = Field(serialization_alias="inputSizeBytes")
    input_format: Optional[SandboxImageBuildInputFormat] = Field(
        default=None,
        serialization_alias="inputFormat",
    )


class SandboxImageBuildUpload(SandboxBaseModel):
    sha256: Optional[str] = None
    url: str
    method: str
    headers: Dict[str, str]
    object_key: str = Field(alias="objectKey")
    expires_in_seconds: int = Field(alias="expiresInSeconds")
    max_upload_bytes: int = Field(alias="maxUploadBytes")


class SandboxImageBuild(SandboxBaseModel):
    enable_gpu_builds: Optional[bool] = Field(default=None, alias="enableGPUBuilds")
    image_ready: Optional[bool] = Field(default=None, alias="imageReady")
    uploaded: Optional[bool] = None
    gpu_uploaded: Optional[bool] = Field(default=None, alias="gpuUploaded")
    gpu_image_ready: Optional[bool] = Field(default=None, alias="gpuImageReady")
    id: str
    team_id: Optional[str] = Field(default=None, alias="teamId")
    user_id: Optional[str] = Field(default=None, alias="userId")
    namespace: Optional[str] = None
    image_name: str = Field(alias="imageName")
    image_id: Optional[str] = Field(default=None, alias="imageId")
    status: SandboxImageBuildStatus
    input_bucket: Optional[str] = Field(default=None, alias="inputBucket")
    input_key: Optional[str] = Field(default=None, alias="inputKey")
    input_sha256: Optional[str] = Field(default=None, alias="inputSha256")
    input_size_bytes: Optional[int] = Field(default=None, alias="inputSizeBytes")
    output_bucket: Optional[str] = Field(default=None, alias="outputBucket")
    output_key: Optional[str] = Field(default=None, alias="outputKey")
    vm_id: Optional[str] = Field(default=None, alias="vmId")
    error_code: Optional[str] = Field(default=None, alias="errorCode")
    error_message: Optional[str] = Field(default=None, alias="errorMessage")
    metadata: Optional[Dict[str, object]] = None
    completed_at: Optional[datetime] = Field(default=None, alias="completedAt")
    created_at: Optional[datetime] = Field(default=None, alias="createdAt")
    updated_at: Optional[datetime] = Field(default=None, alias="updatedAt")

    @field_validator("completed_at", "created_at", "updated_at", mode="before")
    @classmethod
    def parse_image_build_datetimes(cls, value):
        return _parse_optional_datetime(value)


class SandboxImageBuildResolution(SandboxBaseModel):
    """The result of resolving content-derived image inputs.

    image_id is populated only for a ready image. With wait=False, build
    identifies the submitted or joined build, which the caller can poll later.
    """

    outcome: Literal["reused", "joined", "created"]
    image_name: str
    image_id: Optional[str] = None
    build: Optional[SandboxImageBuild] = None


class SandboxImageBuildCreateResult(SandboxBaseModel):
    build: SandboxImageBuild
    upload: Optional[SandboxImageBuildUpload] = None
    uploads: List[SandboxImageBuildUpload] = Field(default_factory=list)


class SandboxDockerImageReuseResult(SandboxBaseModel):
    hit: bool
    build: Optional[SandboxImageBuild] = None


class SandboxImageBuildListParams(SandboxBaseModel):
    status: Optional[SandboxImageBuildStatus] = None
    limit: Optional[int] = None


class SandboxImageBuildListResponse(SandboxBaseModel):
    builds: List[SandboxImageBuild]


class SandboxExecParams(SandboxBaseModel):
    command: str
    args: Optional[List[str]] = None
    cwd: Optional[str] = None
    env: Optional[Dict[str, str]] = None
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")
    timeout_sec: Optional[int] = None
    run_as: Optional[str] = Field(default=None, serialization_alias="runAs")
    use_shell: Optional[bool] = Field(default=None, serialization_alias="useShell")
    # Environment variable name to secret. A start with secrets goes through
    # the control API, which has the platform decrypt them in the sandbox.
    secrets: Optional[Dict[str, SecretReference]] = None
    # A vault, by name, whose entries become environment variables; ``secrets``
    # are merged over it. Starts through the control API like ``secrets``. A
    # vault with customer-protected entries is passed as the reference
    # ``vaults.unwrap()`` returns.
    vault: Optional[Union[str, VaultReference]] = None
    # Fields of a 1Password vault as environment variables, resolved in the
    # sandbox at start. A variable here may not also come from ``vault``,
    # ``secrets`` or ``env``. Starts through the control API like ``secrets``.
    one_password: Optional[OnePasswordSource] = Field(
        default=None, serialization_alias="onePassword"
    )

    @field_validator("secrets", mode="before")
    @classmethod
    def normalize_secrets(cls, value):
        return normalize_secret_references(value)

    @property
    def uses_secrets(self) -> bool:
        """Whether the start delivers secrets, so goes through the control API."""
        return (
            bool(self.secrets)
            or self.vault is not None
            or self.one_password is not None
        )


class SandboxProcessSummary(SandboxBaseModel):
    id: str
    status: SandboxProcessStatus
    command: str
    args: Optional[List[str]] = None
    cwd: str
    pid: Optional[int] = None
    exit_code: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("exit_code", "exitCode"),
        serialization_alias="exit_code",
    )
    started_at: int = Field(
        validation_alias=AliasChoices("started_at", "startedAt"),
        serialization_alias="started_at",
    )
    completed_at: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("completed_at", "completedAt"),
        serialization_alias="completed_at",
    )


class SandboxProcessResult(SandboxBaseModel):
    output_truncated: bool = False
    last_seq: Optional[int] = None
    id: str
    status: SandboxProcessStatus
    exit_code: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("exit_code", "exitCode"),
        serialization_alias="exit_code",
    )
    stdout: str
    stderr: str
    started_at: int = Field(
        validation_alias=AliasChoices("started_at", "startedAt"),
        serialization_alias="started_at",
    )
    completed_at: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("completed_at", "completedAt"),
        serialization_alias="completed_at",
    )
    error: Optional[str] = None


class SandboxProcessListParams(SandboxBaseModel):
    status: Optional[Union[SandboxProcessStatus, List[SandboxProcessStatus]]] = None
    limit: Optional[int] = None
    cursor: Optional[Union[str, int]] = None
    created_after: Optional[int] = None
    created_before: Optional[int] = None


class SandboxProcessListResponse(SandboxBaseModel):
    data: List[SandboxProcessSummary]
    next_cursor: Optional[str] = Field(default=None, alias="next_cursor")


class SandboxProcessWaitParams(SandboxBaseModel):
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")
    timeout_sec: Optional[int] = None


class SandboxProcessStdinParams(SandboxBaseModel):
    data: Optional[Union[str, bytes]] = None
    encoding: Optional[SandboxFileEncoding] = None
    eof: Optional[bool] = None


class SandboxProcessOutputEvent(SandboxBaseModel):
    type: Literal["stdout", "stderr", "system"]
    seq: int
    data: str
    timestamp: int


class SandboxProcessExitEvent(SandboxBaseModel):
    type: Literal["exit"]
    result: SandboxProcessResult


SandboxProcessStreamEvent = Union[SandboxProcessOutputEvent, SandboxProcessExitEvent]


class SandboxFileInfo(SandboxBaseModel):
    path: str
    name: str
    type: SandboxFileType
    size: int
    mode: int
    permissions: str
    owner: str
    group: str
    modified_time: Optional[datetime] = Field(default=None, alias="modifiedTime")
    symlink_target: Optional[str] = Field(default=None, alias="symlinkTarget")

    @field_validator("modified_time", mode="before")
    @classmethod
    def parse_modified_time(cls, value):
        return _parse_optional_datetime_from_millis(value)


class SandboxFileWriteInfo(SandboxBaseModel):
    path: str
    name: str
    type: Optional[SandboxFileType] = None


SandboxFileEntry = SandboxFileInfo


class SandboxFileListOptions(SandboxBaseModel):
    depth: Optional[int] = None


class SandboxFileListParams(SandboxBaseModel):
    path: str
    depth: Optional[int] = None


class SandboxFileListResponse(SandboxBaseModel):
    path: str
    depth: int
    entries: List[SandboxFileInfo]


class SandboxFileReadOptions(SandboxBaseModel):
    offset: Optional[int] = None
    length: Optional[int] = None
    format: Optional[SandboxFileReadFormat] = None


class SandboxFileReadParams(SandboxBaseModel):
    path: str
    offset: Optional[int] = None
    length: Optional[int] = None
    encoding: Optional[SandboxFileEncoding] = None


class SandboxFileReadResult(SandboxBaseModel):
    content: str
    encoding: SandboxFileEncoding
    bytes_read: int = Field(alias="bytesRead")
    truncated: bool
    content_type: Optional[str] = Field(default=None, alias="contentType")


SandboxFileWriteData = Union[str, bytes]


class SandboxFileWriteEntry(SandboxBaseModel):
    path: str
    data: SandboxFileWriteData
    encoding: Optional[SandboxFileEncoding] = None
    append: Optional[bool] = None
    mode: Optional[str] = None


class SandboxFileTextWriteOptions(SandboxBaseModel):
    append: Optional[bool] = None
    mode: Optional[str] = None


class SandboxFileBytesWriteOptions(SandboxBaseModel):
    append: Optional[bool] = None
    mode: Optional[str] = None


class SandboxFileWriteTextParams(SandboxBaseModel):
    path: str
    data: str
    append: Optional[bool] = None
    mode: Optional[str] = None


class SandboxFileWriteBytesParams(SandboxBaseModel):
    path: str
    data: bytes
    append: Optional[bool] = None
    mode: Optional[str] = None


class SandboxFileWriteResult(SandboxBaseModel):
    files: List[SandboxFileWriteInfo]


class SandboxFileUploadParams(SandboxBaseModel):
    path: str
    data: Union[bytes, str]


class SandboxFileTransferResult(SandboxBaseModel):
    path: str
    bytes_written: int = Field(alias="bytesWritten")


class SandboxFileRemoveOptions(SandboxBaseModel):
    recursive: Optional[bool] = None


class SandboxFileDeleteParams(SandboxBaseModel):
    path: str
    recursive: Optional[bool] = None


class SandboxFileMakeDirOptions(SandboxBaseModel):
    parents: Optional[bool] = None
    mode: Optional[str] = None


class SandboxFileMkdirParams(SandboxBaseModel):
    path: str
    parents: Optional[bool] = None
    mode: Optional[str] = None


class SandboxFileMoveParams(SandboxBaseModel):
    source: str
    destination: str
    overwrite: Optional[bool] = None


class SandboxFileCopyParams(SandboxBaseModel):
    source: str
    destination: str
    recursive: Optional[bool] = None
    overwrite: Optional[bool] = None


class SandboxFileChmodParams(SandboxBaseModel):
    path: str
    mode: str
    recursive: Optional[bool] = None


class SandboxFileChownParams(SandboxBaseModel):
    path: str
    uid: Optional[int] = None
    gid: Optional[int] = None
    recursive: Optional[bool] = None


class SandboxFileMutationResult(SandboxBaseModel):
    path: str
    created: Optional[bool] = None


class SandboxFileMoveCopyResult(SandboxBaseModel):
    entry: SandboxFileInfo


class SandboxFileWatchParams(SandboxBaseModel):
    path: str
    recursive: Optional[bool] = None


class SandboxFileWatchEvent(SandboxBaseModel):
    seq: int
    path: str
    op: str
    timestamp: int


class SandboxFileWatchStatus(SandboxBaseModel):
    id: str
    path: str
    recursive: bool
    active: bool
    error: Optional[str] = None
    created_at: int = Field(alias="createdAt")
    stopped_at: Optional[int] = Field(default=None, alias="stoppedAt")
    oldest_seq: int = Field(default=0, alias="oldestSeq")
    last_seq: int = Field(default=0, alias="lastSeq")
    event_count: int = Field(default=0, alias="eventCount")
    events: Optional[List[SandboxFileWatchEvent]] = None


class SandboxFileWatchEventsParams(SandboxBaseModel):
    cursor: Optional[int] = None
    route: Optional[SandboxFileWatchRoute] = None


class SandboxFileWatchEventMessage(SandboxBaseModel):
    type: Literal["event"]
    event: SandboxFileWatchEvent


class SandboxFileWatchDoneEvent(SandboxBaseModel):
    type: Literal["done"]
    status: SandboxFileWatchStatus


SandboxFileWatchStreamEvent = Union[
    SandboxFileWatchEventMessage,
    SandboxFileWatchDoneEvent,
]


class SandboxFileSystemEvent(SandboxBaseModel):
    type: SandboxFileSystemEventType
    name: str


SandboxWatchDirExitCallback = Callable[[Optional[BaseException]], object]


class SandboxPresignFileParams(SandboxBaseModel):
    path: str
    expires_in_seconds: Optional[int] = Field(
        default=None, serialization_alias="expiresInSeconds"
    )
    one_time: Optional[bool] = Field(default=None, serialization_alias="oneTime")


class SandboxPresignedUrl(SandboxBaseModel):
    token: str
    path: str
    method: str
    expires_at: int = Field(alias="expiresAt")
    url: str


class SandboxTerminalCreateParams(SandboxBaseModel):
    command: str
    args: Optional[List[str]] = None
    cwd: Optional[str] = None
    env: Optional[Dict[str, str]] = None
    use_shell: Optional[bool] = Field(default=None, serialization_alias="useShell")
    rows: Optional[int] = None
    cols: Optional[int] = None
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


class SandboxTerminalOutputChunk(SandboxBaseModel):
    seq: int
    data: str
    raw: bytes
    timestamp: int


class SandboxTerminalStatus(SandboxBaseModel):
    id: str
    command: str
    args: Optional[List[str]] = None
    cwd: str
    pid: Optional[int] = None
    running: bool
    exit_code: Optional[int] = Field(default=None, alias="exitCode")
    error: Optional[str] = None
    timed_out: Optional[bool] = Field(default=None, alias="timedOut")
    rows: int
    cols: int
    started_at: int = Field(alias="startedAt")
    finished_at: Optional[int] = Field(default=None, alias="finishedAt")
    output: Optional[List[SandboxTerminalOutputChunk]] = None


class SandboxTerminalWaitParams(SandboxBaseModel):
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")
    include_output: Optional[bool] = Field(
        default=None, serialization_alias="includeOutput"
    )


class SandboxTerminalKillParams(SandboxBaseModel):
    signal: Optional[str] = None
    timeout_ms: Optional[int] = Field(default=None, serialization_alias="timeoutMs")


class SandboxTerminalOutputEvent(SandboxBaseModel):
    type: Literal["output"]
    seq: int
    data: str
    raw: bytes
    timestamp: int


class SandboxTerminalExitEvent(SandboxBaseModel):
    type: Literal["exit"]
    status: SandboxTerminalStatus


SandboxTerminalEvent = Union[SandboxTerminalOutputEvent, SandboxTerminalExitEvent]
