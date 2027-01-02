import asyncio
import functools
import time
import math
from threading import Event
from pathlib import Path
from typing import Dict, List, Optional, Union
from urllib.parse import quote

from ..._request import coerce_request, dump_request
from ....exceptions import HyperbrowserError
from ....models.computer_action import ComputerActionParams, ComputerActionResponse
from ....types.computer_action import ComputerActionParams as ComputerActionParamsDict
from .computer_action import _action_param_model
from ....models.secret import SandboxResolvedSecret
from ....models.sandbox import (
    CompleteSandboxImageBuildParams,
    CreateSandboxParams,
    CreateSandboxImageBuildParams,
    ReuseSandboxDockerImageParams,
    SandboxDetail,
    SandboxGpuType,
    SandboxCapabilities,
    SandboxExecParams,
    SandboxExposeParams,
    SandboxExposeResult,
    SandboxImageBuild,
    SandboxImageBuildResolution,
    SandboxImageSummary,
    SandboxImageBuildCreateResult,
    SandboxDockerImageReuseResult,
    SandboxImageBuildListParams,
    SandboxImageBuildListResponse,
    SandboxImageListParams,
    SandboxImageListResponse,
    SandboxImageInit,
    SandboxListParams,
    SandboxListResponse,
    SandboxMemorySnapshotParams,
    SandboxMemorySnapshotResult,
    SandboxNetworkPolicy,
    SandboxNetworkUpdateResult,
    SandboxTimeoutUpdateParams,
    SandboxTimeoutUpdateResult,
    SandboxKeepaliveResult,
    SandboxPauseResult,
    SandboxResumeParams,
    SandboxRuntimeSession,
    SandboxImageDeleteResult,
    SandboxSnapshotDeleteResult,
    SandboxSnapshotListParams,
    SandboxSnapshotListResponse,
    SandboxSnapshotSummary,
    SandboxUnexposeResult,
    StartSandboxFromSnapshotParams,
)
from ....models.session import BasicResponse
from ....secrets_common import (
    missing_process_id_error,
    request_may_have_arrived,
    sandbox_create_outcome_unknown_error,
    secret_process_id,
    secret_process_start_error,
)
from ....types import (
    CompleteSandboxImageBuildParams as CompleteSandboxImageBuildParamsDict,
    CreateSandboxImageBuildParams as CreateSandboxImageBuildParamsDict,
    ReuseSandboxDockerImageParams as ReuseSandboxDockerImageParamsDict,
    CreateSandboxParams as CreateSandboxParamsDict,
    SandboxExecParams as SandboxExecParamsDict,
    SandboxExposeParams as SandboxExposeParamsDict,
    SandboxImageBuildListParams as SandboxImageBuildListParamsDict,
    SandboxImageInit as SandboxImageInitDict,
    SandboxImageListParams as SandboxImageListParamsDict,
    SandboxListParams as SandboxListParamsDict,
    SandboxMemorySnapshotParams as SandboxMemorySnapshotParamsDict,
    SandboxNetworkPolicy as SandboxNetworkPolicyDict,
    SandboxTimeoutUpdateParams as SandboxTimeoutUpdateParamsDict,
    SandboxResumeParams as SandboxResumeParamsDict,
    SandboxSnapshotListParams as SandboxSnapshotListParamsDict,
    StartSandboxFromSnapshotParams as StartSandboxFromSnapshotParamsDict,
)
from ....sandbox_common import (
    DEFAULT_CREATE_WAIT_SECONDS,
    WAITED_CREATE_TIMEOUT_SECONDS,
    RuntimeConnection,
    ensure_response_ok,
    get_retry_delay_seconds,
    normalize_network_error,
    request_context,
    parse_json_response,
    should_retry_get,
    start_stopwatch,
    worker_wait_seconds,
)
from ..sandboxes.image_resolution import (
    image_build_name,
    matching_image_build,
    completed_image_id,
)
from ..sandboxes.shared import (
    OnePasswordSourceInput,
    VaultSourceInput,
    SecretReferences,
    _build_sandbox_exposed_url,
    _copy_model,
    _expires_within_buffer,
)
from ..sandboxes.image_build import (
    IMAGE_BUILD_SOURCE_PLATFORM,
    docker_build_context_fingerprint,
    docker_image_digest,
    build_docker_image_from_dockerfile,
    make_temp_docker_tag,
    merge_image_init,
    package_docker_build_context_manifest,
    package_docker_image_manifest,
    prepare_docker_image_manifest_source,
    remove_docker_image,
    upload_missing_image_build_artifacts,
)
from .sandboxes.sandbox_files import (
    DEFAULT_WATCH_TIMEOUT_MS,
    SandboxFileWatchHandle,
    SandboxFilesApi,
    SandboxWatchDirHandle,
)
from .sandboxes.sandbox_processes import (
    DEFAULT_PROCESS_KILL_WAIT_SECONDS,
    SandboxProcessHandle,
    SandboxProcessesApi,
)
from .sandboxes.sandbox_terminal import (
    DEFAULT_TERMINAL_KILL_WAIT_SECONDS,
    SandboxTerminalApi,
    SandboxTerminalConnection,
    SandboxTerminalHandle,
)
from .sandboxes.sandbox_transport import RuntimeTransport

__all__ = [
    "DEFAULT_PROCESS_KILL_WAIT_SECONDS",
    "DEFAULT_TERMINAL_KILL_WAIT_SECONDS",
    "DEFAULT_WATCH_TIMEOUT_MS",
    "RuntimeTransport",
    "SandboxFileWatchHandle",
    "SandboxFilesApi",
    "SandboxHandle",
    "SandboxManager",
    "SandboxProcessHandle",
    "SandboxProcessesApi",
    "SandboxTerminalApi",
    "SandboxTerminalConnection",
    "SandboxTerminalHandle",
    "SandboxWatchDirHandle",
]


async def _run_blocking(func, *args, **kwargs):
    loop = asyncio.get_running_loop()
    call = functools.partial(func, *args, **kwargs)
    return await loop.run_in_executor(None, call)


class SandboxHandle:
    def __init__(self, service: "SandboxManager", detail: SandboxDetail):
        self._service = service
        self._detail = detail
        # Only the create response reports them; refreshes keep them.
        self.startup_secrets: Optional[List[SandboxResolvedSecret]] = (
            detail.startup_secrets
        )
        self._runtime_session = self._to_runtime_session(detail)
        self._transport = RuntimeTransport(
            self._resolve_runtime_connection,
            service.runtime_timeout,
            service.runtime_proxy_override,
            getattr(service, "runtime_http", None),
        )
        self.processes = SandboxProcessesApi(
            self._transport,
            self._start_secret_process,
            detail.id,
        )
        self.files = SandboxFilesApi(
            self._transport,
            self._resolve_runtime_socket_info,
            service.runtime_proxy_override,
        )
        self.terminal = SandboxTerminalApi(
            self._transport,
            self._resolve_runtime_socket_info,
            service.runtime_proxy_override,
        )
        self.pty = self.terminal

    @property
    def id(self) -> str:
        return self._detail.id

    @property
    def status(self) -> str:
        return self._detail.status

    @property
    def region(self):
        return self._detail.region

    @property
    def runtime(self):
        return self._detail.runtime

    @property
    def token_expires_at(self):
        return self._detail.token_expires_at

    @property
    def session_url(self) -> str:
        return self._detail.session_url

    @property
    def cpu(self):
        return self._detail.cpu

    @property
    def memory_mib(self):
        return self._detail.memory_mib

    @property
    def disk_mib(self):
        return self._detail.disk_mib

    @property
    def timeout_minutes(self):
        return self._detail.timeout_minutes

    @property
    def expires_at(self):
        return self._detail.expires_at

    @property
    def idle_timeout_minutes(self):
        return self._detail.idle_timeout_minutes

    @property
    def on_timeout(self):
        return self._detail.on_timeout

    @property
    def paused_snapshot_id(self):
        return self._detail.paused_snapshot_id

    @property
    def gpu_type(self) -> Optional[SandboxGpuType]:
        return self._detail.gpu_type

    @property
    def gpu_count(self) -> Optional[int]:
        return self._detail.gpu_count

    @property
    def preempt(self) -> Optional[bool]:
        return self._detail.preempt

    @property
    def capabilities(self) -> Optional[SandboxCapabilities]:
        return self._detail.capabilities

    @property
    def runtime_class(self) -> Optional[str]:
        return self._detail.runtime_class

    @property
    def recording_enabled(self) -> Optional[bool]:
        return self._detail.recording_enabled

    @property
    def close_reason(self) -> Optional[str]:
        return self._detail.close_reason

    @property
    def exposed_ports(self):
        return self._detail.exposed_ports

    @property
    def network(self):
        return self._detail.network

    def to_dict(self):
        return self._detail.model_dump()

    def to_json(self):
        return self.to_dict()

    async def info(self) -> SandboxDetail:
        detail = await self._service.get_detail(self.id)
        self._hydrate(detail)
        return _copy_model(self._detail)

    async def refresh(self) -> "SandboxHandle":
        await self.info()
        return self

    async def computer_action(
        self, params: Union[ComputerActionParamsDict, ComputerActionParams]
    ) -> ComputerActionResponse:
        """Run an action on the image's desktop using sandbox runtime authentication."""
        payload = dump_request(params, _action_param_model(params), name="params")
        response = await self._transport.request_json(
            "/computer-action", method="POST", json_body=payload
        )
        return ComputerActionResponse(**response)

    async def wait_until_ready(
        self,
        *,
        timeout: Optional[float] = 20 * 60,
        poll_interval: float = 3.0,
        cancel_event: Optional[Event] = None,
    ) -> "SandboxHandle":
        """Wait for a runtime without stopping the sandbox on timeout or cancellation.

        The interval backs off to 15 seconds. A sync cancellation event is checked
        between reads; async callers can also cancel the awaiting task.
        """
        if (
            not math.isfinite(poll_interval)
            or poll_interval < 0
            or (timeout is not None and (not math.isfinite(timeout) or timeout < 0))
        ):
            raise ValueError(
                "timeout and poll_interval must be nonnegative finite seconds"
            )
        if not self.id.strip():
            raise HyperbrowserError(
                "Sandbox response is missing its ID", service="control"
            )
        deadline = None if timeout is None else time.monotonic() + timeout
        delay = min(poll_interval, 15.0)
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise HyperbrowserError(
                    f"Stopped waiting for sandbox {self.id}; the sandbox was not stopped",
                    code="wait_cancelled",
                    service="control",
                    details={"sandboxId": self.id},
                )
            if self.status in {"closed", "error", "close-error"}:
                raise HyperbrowserError(
                    f"Sandbox {self.id} ended before becoming ready: {self._detail.close_reason or self.status}",
                    code="sandbox_not_running",
                    service="control",
                    details={
                        "sandboxId": self.id,
                        "status": self.status,
                        "closeReason": self._detail.close_reason,
                    },
                )
            if (
                self.status == "active"
                and self.runtime is not None
                and self._detail.token
            ):
                return self
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise HyperbrowserError(
                    f"Timed out waiting for sandbox {self.id}; the sandbox was not stopped",
                    code="wait_timeout",
                    service="control",
                    details={"sandboxId": self.id},
                )
            try:
                detail = await asyncio.wait_for(
                    self._service.get_detail(
                        self.id,
                        request_timeout=min(self._service.runtime_timeout, remaining)
                        if remaining is not None
                        else self._service.runtime_timeout,
                        retry=False,
                    ),
                    timeout=remaining,
                )
                if detail.id != self.id:
                    raise HyperbrowserError(
                        "Sandbox response returned a different ID", service="control"
                    )
                self._hydrate(detail)
                if self.status != "provisioning" and (
                    self.status != "active"
                    or (self.runtime is not None and self._detail.token)
                ):
                    continue
            except asyncio.TimeoutError:
                # The wait deadline includes the entire read, not each HTTP phase.
                continue
            except HyperbrowserError as error:
                if not error.retryable:
                    raise
            pause = (
                delay
                if deadline is None
                else min(delay, max(0, deadline - time.monotonic()))
            )
            if cancel_event is None:
                await asyncio.sleep(pause)
            else:
                pause_until = time.monotonic() + pause
                while not cancel_event.is_set() and time.monotonic() < pause_until:
                    await asyncio.sleep(min(0.1, pause_until - time.monotonic()))
            delay = min(delay * 2, 15.0)

    async def connect(self) -> "SandboxHandle":
        await self.create_runtime_session(force_refresh=True)
        return self

    async def stop(self) -> BasicResponse:
        response = await self._service.stop(self.id)
        self._clear_runtime_session("closed")
        return response

    def _apply_timeout_result(self, result: SandboxTimeoutUpdateResult) -> None:
        updates: Dict[str, Optional[int]] = {}
        if "timeout_minutes" in result.model_fields_set:
            updates["timeout_minutes"] = result.timeout_minutes
        if "expires_at" in result.model_fields_set:
            updates["expires_at"] = result.expires_at
        if "idle_timeout_minutes" in result.model_fields_set:
            updates["idle_timeout_minutes"] = result.idle_timeout_minutes
        if updates:
            self._detail = self._detail.model_copy(update=updates)

    async def extend_timeout(self, duration_minutes: int) -> SandboxTimeoutUpdateResult:
        result = await self._service.extend_timeout(self.id, duration_minutes)
        self._apply_timeout_result(result)
        return result

    async def set_timeout(self, timeout_minutes: int) -> SandboxTimeoutUpdateResult:
        result = await self._service.set_timeout(self.id, timeout_minutes)
        self._apply_timeout_result(result)
        return result

    async def set_idle_timeout(
        self, idle_timeout_minutes: int
    ) -> SandboxTimeoutUpdateResult:
        result = await self._service.update_timeout(
            self.id, {"idle_timeout_minutes": idle_timeout_minutes}
        )
        self._apply_timeout_result(result)
        return result

    async def refresh_activity(self) -> SandboxKeepaliveResult:
        result = await self._service.refresh_activity(self.id)
        updates: Dict[str, Optional[int]] = {}
        if "expires_at" in result.model_fields_set:
            updates["expires_at"] = result.expires_at
        if "idle_timeout_minutes" in result.model_fields_set:
            updates["idle_timeout_minutes"] = result.idle_timeout_minutes
        if updates:
            self._detail = self._detail.model_copy(update=updates)
        return result

    async def pause(self) -> SandboxPauseResult:
        result = await self._service.pause(self.id)
        self._detail = self._detail.model_copy(
            update={"paused_snapshot_id": result.snapshot_id}
        )
        self._clear_runtime_session("closed")
        return result

    async def create_memory_snapshot(
        self,
        params: Optional[
            Union[SandboxMemorySnapshotParamsDict, SandboxMemorySnapshotParams]
        ] = None,
    ) -> SandboxMemorySnapshotResult:
        return await self._service.create_memory_snapshot(
            self.id,
            params if params is not None else {},
        )

    async def update_network(
        self,
        policy: Union[SandboxNetworkPolicyDict, SandboxNetworkPolicy],
    ) -> SandboxNetworkUpdateResult:
        result = await self._service.update_network(self.id, policy)
        self._detail = self._detail.model_copy(update={"network": result.network})
        return result

    async def clear_network(self) -> SandboxNetworkUpdateResult:
        return await self.update_network(
            SandboxNetworkPolicy(
                allow_internet_access=True,
                allow_out=[],
                deny_out=[],
            )
        )

    async def expose(
        self,
        params: Union[SandboxExposeParamsDict, SandboxExposeParams],
    ) -> SandboxExposeResult:
        result = await self._service.expose(self.id, params, runtime=self.runtime)
        exposed_ports = [
            port for port in self._detail.exposed_ports if port.port != result.port
        ]
        exposed_ports.append(result)
        exposed_ports.sort(key=lambda port: port.port)
        self._detail = self._detail.model_copy(update={"exposed_ports": exposed_ports})
        return result

    async def unexpose(self, port: int) -> SandboxUnexposeResult:
        result = await self._service.unexpose(self.id, port)
        self._detail = self._detail.model_copy(
            update={
                "exposed_ports": [
                    exposed_port
                    for exposed_port in self._detail.exposed_ports
                    if exposed_port.port != port
                ]
            }
        )
        return result

    def get_exposed_url(self, port: int) -> str:
        return _build_sandbox_exposed_url(self.runtime, port)

    async def create_runtime_session(
        self, force_refresh: bool = False
    ) -> SandboxRuntimeSession:
        self._assert_runtime_available()
        if (
            not force_refresh
            and self._runtime_session is not None
            and not _expires_within_buffer(self._runtime_session.token_expires_at)
        ):
            return _copy_model(self._runtime_session)

        detail = await self._service.get_detail(self.id)
        self._hydrate(detail)
        if self._runtime_session is None:
            raise HyperbrowserError(
                f"Sandbox {self.id} is not running",
                status_code=409,
                code="sandbox_not_running",
                retryable=False,
                service="runtime",
            )
        return _copy_model(self._runtime_session)

    async def exec(
        self,
        input: Union[SandboxExecParamsDict, SandboxExecParams, str],
        *,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        timeout_ms: Optional[int] = None,
        timeout_sec: Optional[int] = None,
        run_as: Optional[str] = None,
        max_output_bytes: int = 64 * 1024 * 1024,
        secrets: Optional[SecretReferences] = None,
        vault: Optional[VaultSourceInput] = None,
        one_password: Optional[OnePasswordSourceInput] = None,
    ):
        """Run a command to completion.

        ``secrets`` maps environment variable names to stored secrets (a name,
        or ``{"name": ..., "version": N}``). ``vault`` names a vault whose
        entries become variables too; ``secrets`` win on a clash.
        Customer-protected secrets are passed as the references
        ``secrets.unwrap()`` and ``vaults.unwrap()`` return.
        ``one_password`` sets variables from fields of a 1Password vault
        (``{"token": op_token_secret, "vault": ..., "fields": {ENV: {"item",
        "section", "field"}}}``); those variables may come from nothing else.
        Anything else running as the same user, or as root, in the sandbox can
        read a process's environment, and the sandbox and its later snapshots
        are marked as containing secrets.
        """
        return await self.processes.exec(
            input,
            cwd=cwd,
            env=env,
            timeout_ms=timeout_ms,
            timeout_sec=timeout_sec,
            run_as=run_as,
            max_output_bytes=max_output_bytes,
            secrets=secrets,
            vault=vault,
            one_password=one_password,
        )

    async def _start_secret_process(self, payload: Dict[str, object]) -> dict:
        return await self._service.start_secret_process(self.id, payload)

    async def get_process(self, process_id: str) -> SandboxProcessHandle:
        return await self.processes.get(process_id)

    def _hydrate(self, detail: SandboxDetail) -> None:
        if (
            detail.startup_secrets is None
            and getattr(self, "_detail", None) is not None
            and self._detail.startup_secrets is not None
        ):
            detail = detail.model_copy(
                update={"startup_secrets": self._detail.startup_secrets}
            )
        self._detail = detail
        self.startup_secrets = self._detail.startup_secrets
        self._runtime_session = self._to_runtime_session(detail)

    async def _resolve_runtime_connection(
        self, force_refresh: bool = False
    ) -> RuntimeConnection:
        session = await self.create_runtime_session(force_refresh=force_refresh)
        return RuntimeConnection(
            sandbox_id=self.id,
            base_url=session.runtime.base_url,
            token=session.token,
        )

    async def _resolve_runtime_socket_info(self) -> RuntimeConnection:
        session = await self.create_runtime_session()
        return RuntimeConnection(
            sandbox_id=self.id,
            base_url=session.runtime.base_url,
            token=session.token,
        )

    def _clear_runtime_session(self, status: Optional[str] = None) -> None:
        self._runtime_session = None
        self._detail = self._detail.model_copy(
            update={
                "status": status or self._detail.status,
                "token": None,
                "token_expires_at": None,
            }
        )

    def _assert_runtime_available(self) -> None:
        if self._detail.status == "provisioning":
            raise HyperbrowserError(
                f"Sandbox {self.id} is provisioning; call wait_until_ready() first",
                status_code=409,
                code="sandbox_not_ready",
                service="runtime",
            )
        if self._detail.status in {"closed", "error", "close-error"}:
            raise HyperbrowserError(
                f"Sandbox {self.id} is not running",
                status_code=409,
                code="sandbox_not_running",
                retryable=False,
                service="runtime",
            )

    @staticmethod
    def _to_runtime_session(detail: SandboxDetail) -> Optional[SandboxRuntimeSession]:
        if detail.status != "active" or not detail.token or detail.runtime is None:
            return None
        return SandboxRuntimeSession(
            sandbox_id=detail.id,
            status=detail.status,
            region=detail.region,
            token=detail.token,
            token_expires_at=detail.token_expires_at,
            runtime=detail.runtime,
        )


class SandboxManager:
    def __init__(self, client):
        self._client = client
        self.runtime_timeout = getattr(client, "timeout", 30)
        self.runtime_http = getattr(client, "runtime_http", None)
        self.runtime_proxy_override = getattr(
            client.config,
            "runtime_proxy_override",
            None,
        )

    async def create(
        self,
        params: Union[CreateSandboxParamsDict, CreateSandboxParams],
        *,
        max_wait: float = DEFAULT_CREATE_WAIT_SECONDS,
    ) -> SandboxHandle:
        """Create a sandbox.

        While no Spot worker has room, this keeps trying for up to ``max_wait``
        seconds, because a new worker takes about a minute to start. 0 fails at
        once. The last try can take up to two more minutes to answer.
        """
        if max_wait is None or not max_wait >= 0:
            raise ValueError("max_wait must be a number of seconds, 0 or more")
        # Read the parameters once: a generator among them has only one pass, and
        # the caller can change its own object while this waits.
        request = coerce_request(params, CreateSandboxParams).model_copy(deep=True)
        elapsed = start_stopwatch()
        request_timeout = None
        while True:
            try:
                detail = await self._create_detail(request, request_timeout)
                break
            except HyperbrowserError as error:
                pause = worker_wait_seconds(error)
                if pause is None or elapsed() + pause > max_wait:
                    raise
                refusal = error
            await asyncio.sleep(pause)
            if elapsed() > max_wait:
                raise refusal  # The computer slept.
            # A client without a timeout stays without one.
            if self._client.transport.client.timeout.read is not None:
                request_timeout = max(
                    self.runtime_timeout or 0, WAITED_CREATE_TIMEOUT_SECONDS
                )
        return self.attach(detail)

    async def start_from_snapshot(
        self,
        params: Union[
            StartSandboxFromSnapshotParamsDict,
            StartSandboxFromSnapshotParams,
        ],
    ) -> SandboxHandle:
        normalized = coerce_request(params, StartSandboxFromSnapshotParams)
        return await self.create(normalized.model_dump(exclude_none=True))

    async def get(self, sandbox_id: str) -> SandboxHandle:
        return self.attach(await self.get_detail(sandbox_id))

    async def connect(self, sandbox_id: str) -> SandboxHandle:
        sandbox = await self.get(sandbox_id)
        await sandbox.connect()
        return sandbox

    async def list(
        self,
        params: Optional[Union[SandboxListParamsDict, SandboxListParams]] = None,
    ) -> SandboxListResponse:
        payload = await self._request(
            "GET",
            "/sandboxes",
            params=dump_request(
                params if params is not None else {},
                SandboxListParams,
            ),
        )
        return SandboxListResponse(**payload)

    async def delete_image(self, image: str) -> SandboxImageDeleteResult:
        payload = await self._request("DELETE", f"/images/{quote(str(image), safe='')}")
        return SandboxImageDeleteResult(**payload)

    async def list_images(
        self,
        params: Optional[
            Union[SandboxImageListParamsDict, SandboxImageListParams]
        ] = None,
    ) -> SandboxImageListResponse:
        payload = await self._request(
            "GET",
            "/images",
            params=dump_request(
                params if params is not None else {},
                SandboxImageListParams,
            ),
        )
        return SandboxImageListResponse(**payload)

    async def find_ready_image(
        self, image_name: str, *, enable_gpu_builds: bool = False
    ) -> Optional[SandboxImageSummary]:
        """Find an exact ready team image, including revisions awaiting backup."""
        gpu_ids = None
        page = 1
        while True:
            response = await self.list_images(
                SandboxImageListParams(
                    search=image_name, sources=["team"], page=page, limit=100
                )
            )
            for image in response.images:
                if image.image_name != image_name or not (
                    image.uploaded or image.ready
                ):
                    continue
                if not enable_gpu_builds or image.gpu_image_ready is True:
                    return image
                if image.gpu_image_ready is None:
                    if gpu_ids is None:
                        builds = await self.list_image_builds(
                            {"status": "completed", "limit": 100}
                        )
                        gpu_ids = {
                            build.image_id
                            for build in builds.builds
                            if build.image_name == image_name and build.gpu_image_ready
                        }
                    if image.id in gpu_ids:
                        return image
            if len(response.images) < 100:
                return None
            if response.total_count is not None and page * 100 >= response.total_count:
                return None
            page += 1

    async def get_or_build_image(
        self,
        *,
        context_path: Optional[Union[str, Path]] = None,
        docker_image: Optional[str] = None,
        image_name_prefix: str = "hb",
        dockerfile: str = "Dockerfile",
        platform: str = IMAGE_BUILD_SOURCE_PLATFORM,
        remote_full_context: bool = False,
        expected_context_fingerprint: Optional[str] = None,
        expected_image_digest: Optional[str] = None,
        image_init: Optional[Union[SandboxImageInitDict, SandboxImageInit]] = None,
        image_config_user: Optional[str] = None,
        enable_gpu_builds: bool = False,
        builder_cpus: Optional[int] = None,
        builder_memory_mib: Optional[int] = None,
        builder_scratch_mib: Optional[int] = None,
        force_build: bool = False,
        wait: bool = True,
        poll_interval: float = 3.0,
        wait_timeout: Optional[float] = 35 * 60,
        upload_timeout: Optional[float] = 600,
        temp_dir: Optional[str] = None,
    ) -> SandboxImageBuildResolution:
        """Reuse, join, or build content-derived remote Dockerfile/image inputs.

        Supply exactly one of context_path or docker_image. Names include source
        contents, platform and image initialization overrides. force_build skips
        ready-image lookup, but joins matching active builds and retains builder
        layer/artifact caches. Canceling polling never cancels the backend build.
        wait_timeout applies to this caller's polling, independently of uploads.
        This composes existing APIs; lookup plus creation is not server-atomic.
        """
        if enable_gpu_builds and docker_image is not None:
            raise ValueError("GPU image builds require a remote Dockerfile context")
        platform = platform.strip().lower()
        if platform != "linux/amd64":
            raise ValueError("Image builds require platform='linux/amd64'")
        if (context_path is None) == (docker_image is None):
            raise ValueError("Supply exactly one of context_path or docker_image")
        if context_path is not None:
            if expected_image_digest is not None:
                raise ValueError("expected_image_digest requires docker_image")
            fingerprint = expected_context_fingerprint
            if fingerprint is None:
                fingerprint = await _run_blocking(
                    docker_build_context_fingerprint,
                    context_path,
                    dockerfile=dockerfile,
                    force_full_context=remote_full_context,
                )
            source = "dockerfile"
            input_format = "dockerfile_context_manifest_v1"
        else:
            if (
                expected_context_fingerprint is not None
                or remote_full_context
                or dockerfile != "Dockerfile"
            ):
                raise ValueError("Dockerfile context options require context_path")
            fingerprint = expected_image_digest
            if fingerprint is None:
                fingerprint = await _run_blocking(
                    docker_image_digest, docker_image, platform=platform
                )
            source = "prebuilt"
            input_format = "docker_image_manifest_v1"
        image_name = image_build_name(
            source=source,
            fingerprint=fingerprint,
            name_prefix=image_name_prefix,
            platform=platform,
            image_init=image_init,
            image_config_user=image_config_user,
            enable_gpu_builds=enable_gpu_builds,
        )
        if not force_build:
            image = await self.find_ready_image(
                image_name, **({"enable_gpu_builds": True} if enable_gpu_builds else {})
            )
            if image is not None:
                return SandboxImageBuildResolution(
                    outcome="reused",
                    image_name=image_name,
                    image_id=image.id,
                )
        common = dict(
            image_name=image_name,
            platform=platform,
            image_init=image_init,
            image_config_user=image_config_user,
            builder_cpus=builder_cpus,
            builder_memory_mib=builder_memory_mib,
            builder_scratch_mib=builder_scratch_mib,
            **({"enable_gpu_builds": True} if enable_gpu_builds else {}),
            wait=False,
            upload_timeout=upload_timeout,
            temp_dir=temp_dir,
        )
        common = {
            key: value
            for key, value in common.items()
            if not (key.startswith("builder_") and value is None)
        }
        outcome = "created"
        try:
            if context_path is not None:
                build = await self.build_image_from_dockerfile(
                    context_path=context_path,
                    dockerfile=dockerfile,
                    remote=True,
                    remote_full_context=remote_full_context,
                    expected_context_fingerprint=fingerprint,
                    **common,
                )
            else:
                build = await self.build_image_from_docker_image(
                    docker_image=docker_image,
                    expected_image_digest=fingerprint,
                    **common,
                )
        except HyperbrowserError as error:
            existing = matching_image_build(
                error, image_name, input_format, enable_gpu_builds=enable_gpu_builds
            )
            if existing is None:
                raise
            build = existing
            outcome = "joined"
        if wait and (
            build.status != "completed"
            or (
                (enable_gpu_builds or build.enable_gpu_builds)
                and not build.gpu_image_ready
            )
        ):
            build = await self.wait_for_image_build(
                build.id,
                poll_interval=poll_interval,
                timeout=wait_timeout,
                **({"enable_gpu_builds": True} if enable_gpu_builds else {}),
            )
        return SandboxImageBuildResolution(
            outcome=outcome,
            image_name=image_name,
            image_id=completed_image_id(build, enable_gpu_builds=enable_gpu_builds),
            build=build,
        )

    async def list_snapshots(
        self,
        params: Optional[
            Union[SandboxSnapshotListParamsDict, SandboxSnapshotListParams]
        ] = None,
    ) -> SandboxSnapshotListResponse:
        payload = await self._request(
            "GET",
            "/snapshots",
            params=dump_request(
                params if params is not None else {},
                SandboxSnapshotListParams,
            ),
        )
        return SandboxSnapshotListResponse(**payload)

    async def get_snapshot(self, snapshot: str) -> SandboxSnapshotSummary:
        payload = await self._request(
            "GET", f"/snapshots/{quote(str(snapshot), safe='')}"
        )
        return SandboxSnapshotSummary(**payload["snapshot"])

    async def delete_snapshot(self, snapshot: str) -> SandboxSnapshotDeleteResult:
        payload = await self._request(
            "DELETE", f"/snapshots/{quote(str(snapshot), safe='')}"
        )
        return SandboxSnapshotDeleteResult(**payload)

    async def stop(self, sandbox_id: str) -> BasicResponse:
        payload = await self._request(
            "PUT", f"/sandbox/{quote(str(sandbox_id), safe='')}/stop"
        )
        return BasicResponse(**payload)

    async def create_image_build(
        self,
        params: Union[
            CreateSandboxImageBuildParamsDict,
            CreateSandboxImageBuildParams,
        ],
    ) -> SandboxImageBuildCreateResult:
        payload = await self._request(
            "POST",
            "/images/builds",
            data=dump_request(params, CreateSandboxImageBuildParams),
        )
        return SandboxImageBuildCreateResult(**payload)

    async def get_image_build(self, build_id: str) -> SandboxImageBuild:
        payload = await self._request(
            "GET", f"/images/builds/{quote(str(build_id), safe='')}"
        )
        return SandboxImageBuild(**payload["build"])

    async def reuse_docker_image(
        self,
        params: Union[
            ReuseSandboxDockerImageParamsDict,
            ReuseSandboxDockerImageParams,
        ],
    ) -> SandboxDockerImageReuseResult:
        payload = await self._request(
            "POST",
            "/images/builds/reuse",
            data=dump_request(params, ReuseSandboxDockerImageParams),
        )
        return SandboxDockerImageReuseResult(**payload)

    async def complete_image_build(
        self,
        build_id: str,
        params: Union[
            CompleteSandboxImageBuildParamsDict,
            CompleteSandboxImageBuildParams,
        ],
    ) -> SandboxImageBuild:
        payload = await self._request(
            "POST",
            f"/images/builds/{quote(str(build_id), safe='')}/complete",
            data=dump_request(params, CompleteSandboxImageBuildParams),
        )
        return SandboxImageBuild(**payload["build"])

    async def cancel_image_build(self, build_id: str) -> SandboxImageBuild:
        payload = await self._request(
            "POST", f"/images/builds/{quote(str(build_id), safe='')}/cancel"
        )
        return SandboxImageBuild(**payload["build"])

    async def list_image_builds(
        self,
        params: Optional[
            Union[SandboxImageBuildListParamsDict, SandboxImageBuildListParams]
        ] = None,
    ) -> SandboxImageBuildListResponse:
        payload = await self._request(
            "GET",
            "/images/builds",
            params=dump_request(
                params if params is not None else {},
                SandboxImageBuildListParams,
            ),
        )
        return SandboxImageBuildListResponse(**payload)

    async def wait_for_image_build(
        self,
        build_id: str,
        *,
        enable_gpu_builds: bool = False,
        poll_interval: float = 3.0,
        timeout: Optional[float] = 35 * 60,
    ) -> SandboxImageBuild:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            build = await self.get_image_build(build_id)
            needs_gpu = enable_gpu_builds or build.enable_gpu_builds
            if (
                needs_gpu
                and build.metadata
                and build.metadata.get("ociPublicationError")
            ):
                raise RuntimeError(
                    "GPU image publication failed. Please rebuild the image."
                )
            if build.status == "completed" and (not needs_gpu or build.gpu_image_ready):
                return build
            if build.status == "failed":
                message = build.error_message or "image build failed"
                if build.error_code:
                    message = f"image build failed [{build.error_code}]: {message}"
                raise RuntimeError(message)
            if build.status == "canceled":
                raise RuntimeError(f"image build {build.status}")
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"timed out waiting for image build {build_id}")
            await asyncio.sleep(poll_interval)

    async def build_image_from_docker_image(
        self,
        *,
        docker_image: str,
        image_name: str,
        expected_image_digest: Optional[str] = None,
        platform: str = IMAGE_BUILD_SOURCE_PLATFORM,
        image_init: Optional[Union[SandboxImageInitDict, SandboxImageInit]] = None,
        image_config_user: Optional[str] = None,
        enable_gpu_builds: bool = False,
        builder_cpus: Optional[int] = None,
        builder_memory_mib: Optional[int] = None,
        builder_scratch_mib: Optional[int] = None,
        wait: bool = True,
        poll_interval: float = 3.0,
        wait_timeout: Optional[float] = 35 * 60,
        temp_dir: Optional[str] = None,
        upload_timeout: Optional[float] = None,
    ) -> SandboxImageBuild:
        if enable_gpu_builds:
            raise ValueError("GPU image builds require a remote Dockerfile context")
        source = await _run_blocking(
            prepare_docker_image_manifest_source,
            docker_image,
            platform=platform,
        )
        try:
            if (
                expected_image_digest is not None
                and source.image_digest != expected_image_digest.lower()
            ):
                raise RuntimeError(
                    "Docker image changed after its cache identity was computed. "
                    "Retry with a fresh image digest."
                )
            explicit_image_init = (
                coerce_request(image_init, SandboxImageInit, name="image_init")
                if image_init is not None
                else None
            )
            normalized_image_init = merge_image_init(
                source.image_init,
                explicit_image_init,
            )
            normalized_image_config_user = (
                image_config_user
                if image_config_user is not None
                else source.image_config_user
            )
            try:
                reused = await self.reuse_docker_image(
                    ReuseSandboxDockerImageParams(
                        image_name=image_name,
                        source_image_digest=source.image_digest,
                        source_platform=platform,
                        image_config_user=normalized_image_config_user,
                        image_init=normalized_image_init,
                    )
                )
            except HyperbrowserError as error:
                if error.status_code != 404:
                    raise
                reused = None
            if reused is not None and reused.hit:
                if reused.build is None:
                    raise RuntimeError(
                        "exact image cache response is missing its completed build"
                    )
                return reused.build

            packaged = await _run_blocking(
                package_docker_image_manifest,
                docker_image,
                source.image_digest,
                source.config,
                platform=platform,
                temp_dir=temp_dir,
            )
            build_id = None
            build_started = False
            try:
                artifact = packaged.artifact
                create_result = await self.create_image_build(
                    CreateSandboxImageBuildParams(
                        image_name=image_name,
                        input_sha256=artifact.sha256_hex,
                        input_size_bytes=artifact.size_bytes,
                        input_format=artifact.input_format,
                        source_platform=artifact.source_platform,
                        image_config_user=normalized_image_config_user,
                        image_init=normalized_image_init,
                        docker_image_manifest=packaged.manifest,
                        builder_cpus=builder_cpus,
                        builder_memory_mib=builder_memory_mib,
                        builder_scratch_mib=builder_scratch_mib,
                    )
                )
                build_id = create_result.build.id
                await _run_blocking(
                    upload_missing_image_build_artifacts,
                    create_result.uploads,
                    packaged.layers,
                    label="Docker image layer",
                    timeout=upload_timeout,
                )
                build = await self._complete_image_build_resilient(
                    build_id,
                    artifact,
                )
                build_started = True
                if wait:
                    return await self.wait_for_image_build(
                        build.id,
                        poll_interval=poll_interval,
                        timeout=wait_timeout,
                    )
                return build
            except Exception:
                if build_id is not None and not build_started:
                    try:
                        await self.cancel_image_build(build_id)
                    except Exception:
                        pass
                raise
            finally:
                await _run_blocking(packaged.cleanup)
        finally:
            await _run_blocking(source.cleanup)

    async def _complete_image_build_resilient(
        self,
        build_id: str,
        artifact,
    ) -> SandboxImageBuild:
        params = CompleteSandboxImageBuildParams(
            input_sha256=artifact.sha256_hex,
            input_size_bytes=artifact.size_bytes,
            input_format=artifact.input_format,
        )
        try:
            return await self.complete_image_build(build_id, params)
        except HyperbrowserError as exc:
            if exc.status_code != 409:
                raise
            if "already in progress" in str(exc).lower():
                return await self.get_image_build(build_id)
            current = await self.get_image_build(build_id)
            if current.status not in ("awaiting_upload", "upload_verified"):
                raise
            await asyncio.sleep(2)
            return await self.complete_image_build(build_id, params)

    async def _build_image_from_remote_dockerfile(
        self,
        *,
        context_path,
        image_name: str,
        enable_gpu_builds: bool,
        dockerfile,
        platform: str,
        remote_full_context: bool,
        expected_context_fingerprint: Optional[str],
        image_init: Optional[Union[SandboxImageInitDict, SandboxImageInit]],
        image_config_user: Optional[str],
        builder_cpus: Optional[int],
        builder_memory_mib: Optional[int],
        builder_scratch_mib: Optional[int],
        wait: bool,
        poll_interval: float,
        wait_timeout: Optional[float],
        temp_dir: Optional[str],
        upload_timeout: Optional[float],
    ) -> SandboxImageBuild:
        packaged = await _run_blocking(
            package_docker_build_context_manifest,
            context_path,
            dockerfile=dockerfile,
            force_full_context=remote_full_context,
            expected_context_fingerprint=expected_context_fingerprint,
            temp_dir=temp_dir,
        )
        build_id = None
        build_started = False
        try:
            normalized_image_init = (
                coerce_request(image_init, SandboxImageInit, name="image_init")
                if image_init is not None
                else None
            )
            artifact = packaged.artifact
            create_result = await self.create_image_build(
                CreateSandboxImageBuildParams(
                    image_name=image_name,
                    enable_gpu_builds=True if enable_gpu_builds else None,
                    input_sha256=artifact.sha256_hex,
                    input_size_bytes=artifact.size_bytes,
                    input_format=artifact.input_format,
                    source_platform=artifact.source_platform,
                    dockerfile_path=packaged.manifest.dockerfile_path,
                    image_config_user=image_config_user,
                    image_init=normalized_image_init,
                    context_manifest=packaged.manifest,
                    builder_cpus=builder_cpus,
                    builder_memory_mib=builder_memory_mib,
                    builder_scratch_mib=builder_scratch_mib,
                )
            )
            build_id = create_result.build.id
            await _run_blocking(
                upload_missing_image_build_artifacts,
                create_result.uploads,
                packaged.bundles,
                label="build context bundle",
                timeout=upload_timeout,
            )
            build = await self._complete_image_build_resilient(build_id, artifact)
            build_started = True
            if wait:
                return await self.wait_for_image_build(
                    build.id,
                    poll_interval=poll_interval,
                    timeout=wait_timeout,
                    **({"enable_gpu_builds": True} if enable_gpu_builds else {}),
                )
            return build
        except Exception:
            if build_id is not None and not build_started:
                try:
                    await self.cancel_image_build(build_id)
                except Exception:
                    pass
            raise
        finally:
            await _run_blocking(packaged.cleanup)

    async def build_image_from_dockerfile(
        self,
        *,
        context_path,
        image_name: str,
        dockerfile="Dockerfile",
        remote: bool = True,
        remote_full_context: bool = False,
        expected_context_fingerprint: Optional[str] = None,
        docker_tag: Optional[str] = None,
        platform: str = IMAGE_BUILD_SOURCE_PLATFORM,
        build_args: Optional[Dict[str, str]] = None,
        image_init: Optional[Union[SandboxImageInitDict, SandboxImageInit]] = None,
        image_config_user: Optional[str] = None,
        enable_gpu_builds: bool = False,
        builder_cpus: Optional[int] = None,
        builder_memory_mib: Optional[int] = None,
        builder_scratch_mib: Optional[int] = None,
        wait: bool = True,
        poll_interval: float = 3.0,
        wait_timeout: Optional[float] = 35 * 60,
        temp_dir: Optional[str] = None,
        upload_timeout: Optional[float] = None,
    ) -> SandboxImageBuild:
        if enable_gpu_builds and not remote:
            raise ValueError("GPU image builds require remote=True")
        if remote:
            if docker_tag is not None or build_args:
                raise ValueError(
                    "docker_tag and build_args require remote=False; remote "
                    "Dockerfile builds send the build context to Hyperbrowser"
                )
            return await self._build_image_from_remote_dockerfile(
                context_path=context_path,
                image_name=image_name,
                enable_gpu_builds=enable_gpu_builds,
                dockerfile=dockerfile,
                platform=platform,
                remote_full_context=remote_full_context,
                expected_context_fingerprint=expected_context_fingerprint,
                image_init=image_init,
                image_config_user=image_config_user,
                builder_cpus=builder_cpus,
                builder_memory_mib=builder_memory_mib,
                builder_scratch_mib=builder_scratch_mib,
                wait=wait,
                poll_interval=poll_interval,
                wait_timeout=wait_timeout,
                temp_dir=temp_dir,
                upload_timeout=upload_timeout,
            )
        if expected_context_fingerprint is not None:
            raise ValueError("expected_context_fingerprint requires remote=True")
        tag = docker_tag or make_temp_docker_tag()
        remove_tag = docker_tag is None
        try:
            await _run_blocking(
                build_docker_image_from_dockerfile,
                context_path=context_path,
                dockerfile=dockerfile,
                tag=tag,
                platform=platform,
                build_args=build_args,
            )
            return await self.build_image_from_docker_image(
                docker_image=tag,
                image_name=image_name,
                platform=platform,
                image_init=image_init,
                image_config_user=image_config_user,
                builder_cpus=builder_cpus,
                builder_memory_mib=builder_memory_mib,
                builder_scratch_mib=builder_scratch_mib,
                wait=wait,
                poll_interval=poll_interval,
                wait_timeout=wait_timeout,
                temp_dir=temp_dir,
                upload_timeout=upload_timeout,
            )
        finally:
            if remove_tag:
                await _run_blocking(remove_docker_image, tag)

    async def get_runtime_session(self, sandbox_id: str) -> SandboxRuntimeSession:
        detail = await self.get_detail(sandbox_id)
        session = SandboxHandle._to_runtime_session(detail)
        if session is None:
            raise HyperbrowserError(
                f"Sandbox {sandbox_id} is not running",
                status_code=409,
                code="sandbox_not_running",
                retryable=False,
                service="runtime",
            )
        return session

    async def get_detail(
        self,
        sandbox_id: str,
        *,
        request_timeout: Optional[float] = None,
        retry: bool = True,
    ) -> SandboxDetail:
        payload = await self._request(
            "GET",
            f"/sandbox/{quote(str(sandbox_id), safe='')}",
            request_timeout=request_timeout,
            retry=retry,
        )
        return SandboxDetail(**payload)

    def attach(self, detail: SandboxDetail) -> SandboxHandle:
        return SandboxHandle(self, detail)

    async def create_memory_snapshot(
        self,
        sandbox_id: str,
        params: Optional[
            Union[SandboxMemorySnapshotParamsDict, SandboxMemorySnapshotParams]
        ] = None,
    ) -> SandboxMemorySnapshotResult:
        payload = await self._request(
            "POST",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/snapshot",
            data=dump_request(
                params if params is not None else {},
                SandboxMemorySnapshotParams,
            ),
        )
        return SandboxMemorySnapshotResult(**payload)

    async def update_network(
        self,
        sandbox_id: str,
        policy: Union[SandboxNetworkPolicyDict, SandboxNetworkPolicy],
    ) -> SandboxNetworkUpdateResult:
        payload = await self._request(
            "PUT",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/network",
            data=dump_request(
                policy,
                SandboxNetworkPolicy,
                exclude_unset=True,
                name="policy",
            ),
        )
        return SandboxNetworkUpdateResult(**payload)

    async def extend_timeout(
        self, sandbox_id: str, duration_minutes: int
    ) -> SandboxTimeoutUpdateResult:
        return await self.update_timeout(
            sandbox_id, {"duration_minutes": duration_minutes}
        )

    async def set_timeout(
        self, sandbox_id: str, timeout_minutes: int
    ) -> SandboxTimeoutUpdateResult:
        return await self.update_timeout(
            sandbox_id, {"timeout_minutes": timeout_minutes}
        )

    async def update_timeout(
        self,
        sandbox_id: str,
        params: Union[SandboxTimeoutUpdateParamsDict, SandboxTimeoutUpdateParams],
    ) -> SandboxTimeoutUpdateResult:
        payload = await self._request(
            "PATCH",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/timeout",
            data=dump_request(
                params,
                SandboxTimeoutUpdateParams,
                exclude_unset=True,
                name="params",
            ),
        )
        return SandboxTimeoutUpdateResult(**payload)

    async def refresh_activity(self, sandbox_id: str) -> SandboxKeepaliveResult:
        payload = await self._request(
            "POST",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/keepalive",
            data={},
        )
        return SandboxKeepaliveResult(**payload)

    async def pause(self, sandbox_id: str) -> SandboxPauseResult:
        payload = await self._request(
            "POST",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/pause",
            data={},
        )
        return SandboxPauseResult(**payload)

    async def resume(
        self,
        sandbox_id: str,
        params: Optional[Union[SandboxResumeParamsDict, SandboxResumeParams]] = None,
    ) -> SandboxHandle:
        payload = await self._request(
            "POST",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/resume",
            data=dump_request(
                params if params is not None else {},
                SandboxResumeParams,
                exclude_unset=True,
                name="params",
            ),
        )
        return SandboxHandle(self, SandboxDetail(**payload))

    async def expose(
        self,
        sandbox_id: str,
        params: Union[SandboxExposeParamsDict, SandboxExposeParams],
        *,
        runtime=None,
    ) -> SandboxExposeResult:
        payload = await self._request(
            "POST",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/expose",
            data=dump_request(params, SandboxExposeParams),
        )
        target_runtime = runtime or (await self.get_detail(sandbox_id)).runtime
        if "url" not in payload:
            payload["url"] = _build_sandbox_exposed_url(target_runtime, payload["port"])
        return SandboxExposeResult(**payload)

    async def unexpose(self, sandbox_id: str, port: int) -> SandboxUnexposeResult:
        payload = await self._request(
            "POST",
            f"/sandbox/{quote(str(sandbox_id), safe='')}/unexpose",
            data={"port": port},
        )
        return SandboxUnexposeResult(**payload)

    async def start_secret_process(
        self, sandbox_id: str, payload: Dict[str, object]
    ) -> dict:
        """Start a sandbox process with secrets through the control API.

        Returns the raw ``{"process": ..., "secrets": [...]}`` response. Prefer
        ``sandbox.exec(..., secrets=...)`` or ``sandbox.processes.start``.
        """
        try:
            response = await self._request(
                "POST",
                f"/sandbox/{quote(str(sandbox_id), safe='')}/processes",
                data=payload,
            )
        except HyperbrowserError as error:
            raise secret_process_start_error(sandbox_id, error)
        process = response.get("process") if isinstance(response, dict) else None
        process_id = secret_process_id(process)
        if not process_id:
            raise missing_process_id_error(sandbox_id)
        return dict(response, process=dict(process, id=process_id))

    async def _create_detail(
        self,
        params: Union[CreateSandboxParamsDict, CreateSandboxParams],
        request_timeout: Optional[float] = None,
    ) -> SandboxDetail:
        normalized = coerce_request(params, CreateSandboxParams)
        data = dump_request(normalized, CreateSandboxParams)
        delivers_secrets = (
            bool(normalized.secrets)
            or normalized.vault is not None
            or normalized.one_password is not None
        )
        try:
            payload = await self._request(
                "POST", "/sandbox", data=data, request_timeout=request_timeout
            )
            detail = SandboxDetail(**payload)
            if delivers_secrets and not detail.id.strip():
                raise ValueError(
                    "The API accepted the create but returned no sandbox ID"
                )
            return detail
        except Exception as error:
            # A create that may have reached the API may be running its
            # startup command with the secrets, so it must not look retryable.
            if delivers_secrets and request_may_have_arrived(error):
                raise sandbox_create_outcome_unknown_error(error)
            raise

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, object]] = None,
        data: Optional[Dict[str, object]] = None,
        request_timeout: Optional[float] = None,
        retry: bool = True,
    ):
        failed_attempt = 1
        while True:
            try:
                response = await self._client.transport.client.request(
                    method,
                    self._client._build_url(path),
                    params={
                        key: value
                        for key, value in (params or {}).items()
                        if value is not None
                    },
                    json=data,
                    **(
                        {"timeout": request_timeout}
                        if request_timeout is not None
                        else {}
                    ),
                )
                ensure_response_ok(response, "control")
            except BaseException as cause:
                error = normalize_network_error(
                    cause,
                    "control",
                    "Unknown error occurred",
                    request_context(method, path),
                )
                if not retry or not should_retry_get(method, error, failed_attempt):
                    raise error
                await asyncio.sleep(get_retry_delay_seconds(failed_attempt))
                failed_attempt += 1
                continue

            return parse_json_response(response, "control")
