import warnings
from collections.abc import Mapping
from datetime import datetime
from typing import Dict, IO, List, Optional, Union, overload
from urllib.parse import quote

from .sandboxes.sandbox_files import SandboxFilesApi
from .sandboxes.sandbox_processes import SandboxProcessHandle, SandboxProcessesApi
from .sandboxes.sandbox_terminal import SandboxTerminalApi
from .sandboxes.sandbox_transport import RuntimeTransport
from .session_credentials import SessionCredentialsManager
from .session_code import SessionPlaywrightManager, SessionReplManager
from .webmcp import WebMCPManager

from hyperbrowser.client._request import coerce_request, dump_request
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.sandbox_common import RuntimeConnection
from hyperbrowser.types import (
    CaptchaEvaluationParams as CaptchaEvaluationParamsDict,
    CreateSessionParams as CreateSessionParamsDict,
    SandboxExecParams as SandboxExecParamsDict,
    SessionEventLogListParams as SessionEventLogListParamsDict,
    SessionGetParams as SessionGetParamsDict,
    SessionListParams as SessionListParamsDict,
    UpdateSessionProfileParams as UpdateSessionProfileParamsDict,
    UpdateSessionProxyParams as UpdateSessionProxyParamsDict,
    UpdateSessionScreenParams as UpdateSessionScreenParamsDict,
    UpdateSessionSolveCaptchasParams as UpdateSessionSolveCaptchasParamsDict,
)

from ..sandboxes.shared import (
    OnePasswordSourceInput,
    SecretReferences,
    VaultSourceInput,
    _copy_model,
    _expires_within_buffer,
)
from ....models.consts import SessionRegion
from ....models.sandbox import (
    SandboxExecParams,
    SandboxProcessResult,
    SandboxRuntimeTarget,
    SessionRuntimeDetail,
)

from ....models.session import (
    BasicResponse,
    CaptchaEvaluationParams,
    CaptchaEvaluationResponse,
    CreateSessionParams,
    CreateSessionSnapshotResponse,
    GetActiveSessionsCountResponse,
    GetSessionDownloadsUrlResponse,
    GetSessionRecordingUrlResponse,
    GetSessionVideoRecordingUrlResponse,
    SessionDetail,
    SessionListParams,
    SessionListResponse,
    SessionRecording,
    UploadFileResponse,
    SessionEventLogListParams,
    SessionEventLogListResponse,
    UpdateSessionProfileParams,
    UpdateSessionProxyParams,
    UpdateSessionScreenParams,
    UpdateSessionSolveCaptchasParams,
    UpdateSessionSolveCaptchasResponse,
    SessionGetParams,
)

CAPTCHA_EVALUATION_REQUEST_TIMEOUT_SECONDS = 185


class SessionEventLogsManager:
    def __init__(self, client):
        self._client = client

    async def list(
        self,
        session_id: str,
        params: Optional[
            Union[SessionEventLogListParamsDict, SessionEventLogListParams]
        ] = None,
    ) -> SessionEventLogListResponse:
        if params is None:
            params = SessionEventLogListParams()
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{session_id}/event-logs"),
            params=dump_request(params, SessionEventLogListParams),
        )
        return SessionEventLogListResponse(**response.data)


class SessionRuntimeHandle:
    """Async handle for running processes, file operations, and terminals inside
    an eligible VM-backed browser session."""

    def __init__(self, service: "SessionManager", detail: SessionRuntimeDetail):
        self._service = service
        self._detail = detail
        runtime_timeout = getattr(service._client, "timeout", 30)
        runtime_proxy_override = getattr(
            service._client.config, "runtime_proxy_override", None
        )
        self._transport = RuntimeTransport(
            self._resolve_runtime_connection,
            runtime_timeout,
            runtime_proxy_override,
        )
        self.processes = SandboxProcessesApi(
            self._transport,
            self._start_secret_process,
            detail.id,
        )
        self.files = SandboxFilesApi(
            self._transport,
            self._resolve_runtime_socket_info,
            runtime_proxy_override,
        )
        self.terminal = SandboxTerminalApi(
            self._transport,
            self._resolve_runtime_socket_info,
            runtime_proxy_override,
        )
        self.pty = self.terminal

    @property
    def id(self) -> str:
        return self._detail.id

    @property
    def status(self) -> str:
        return self._detail.status

    @property
    def region(self) -> Optional[SessionRegion]:
        return self._detail.region

    @property
    def runtime(self) -> Optional[SandboxRuntimeTarget]:
        return self._detail.runtime

    @property
    def token_expires_at(self) -> Optional[datetime]:
        return self._detail.token_expires_at

    @property
    def session_url(self) -> Optional[str]:
        return self._detail.session_url

    def to_dict(self):
        return self._detail.model_dump()

    def to_json(self):
        return self.to_dict()

    async def info(self) -> SessionRuntimeDetail:
        detail = await self._service._get_runtime_detail(self.id)
        self._detail = detail
        return _copy_model(self._detail)

    async def refresh(self) -> "SessionRuntimeHandle":
        await self.info()
        return self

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
    ) -> SandboxProcessResult:
        """Run a command to completion in the browser session VM.

        Pass ``run_as="root"`` when starting privileged network daemons such as
        ``tailscaled`` or ``wg-quick``.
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
        return await self._service._client.sandboxes.start_secret_process(
            self.id, payload
        )

    async def get_process(self, process_id: str) -> SandboxProcessHandle:
        return await self.processes.get(process_id)

    async def _resolve_runtime_connection(
        self, force_refresh: bool = False
    ) -> RuntimeConnection:
        if self._detail.status in {"closed", "error", "close-error"}:
            raise HyperbrowserError(
                f"Session {self.id} runtime is not running",
                status_code=409,
                code="session_runtime_not_running",
                retryable=False,
                service="runtime",
            )
        if (
            not force_refresh
            and self._detail.status == "active"
            and self._detail.token
            and self._detail.runtime is not None
            and not _expires_within_buffer(self._detail.token_expires_at)
        ):
            return RuntimeConnection(
                sandbox_id=self.id,
                base_url=self._detail.runtime.base_url,
                token=self._detail.token,
            )

        detail = await self._service._get_runtime_detail(self.id)
        self._detail = detail
        if detail.status != "active" or not detail.token or detail.runtime is None:
            raise HyperbrowserError(
                f"Session {self.id} runtime is not running",
                status_code=409,
                code="session_runtime_not_running",
                retryable=False,
                service="runtime",
            )
        return RuntimeConnection(
            sandbox_id=self.id,
            base_url=detail.runtime.base_url,
            token=detail.token,
        )

    async def _resolve_runtime_socket_info(self) -> RuntimeConnection:
        return await self._resolve_runtime_connection()


class SessionManager:
    _has_warned_update_profile_params_boolean_deprecated: bool = False

    def __init__(self, client):
        self._client = client
        self.event_logs = SessionEventLogsManager(client)
        self.playwright = SessionPlaywrightManager(client)
        self.repl = SessionReplManager(client)
        self.webmcp = WebMCPManager(client)
        self.credentials = SessionCredentialsManager(client)

    async def create(
        self,
        params: Optional[Union[CreateSessionParamsDict, CreateSessionParams]] = None,
    ) -> SessionDetail:
        response = await self._client.transport.post(
            self._client._build_url("/session"),
            data=({} if params is None else dump_request(params, CreateSessionParams)),
        )
        return SessionDetail(**response.data)

    async def get(
        self,
        id: str,
        params: Optional[Union[SessionGetParamsDict, SessionGetParams]] = None,
    ) -> SessionDetail:
        if params is None:
            params = SessionGetParams()
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{id}"),
            params=dump_request(params, SessionGetParams),
        )
        return SessionDetail(**response.data)

    async def connect_runtime(self, id: str) -> SessionRuntimeHandle:
        """Connect to the sandbox runtime of an eligible VM-backed browser session.

        Returns a handle supporting process execution (including ``run_as="root"``),
        file operations, and terminal sessions without requiring full sandbox
        metadata fields.
        """
        detail = await self._get_runtime_detail(id)
        if detail.status != "active" or not detail.token or detail.runtime is None:
            raise HyperbrowserError(
                f"Session {id} runtime is not running",
                status_code=409,
                code="session_runtime_not_running",
                retryable=False,
                service="runtime",
            )
        return SessionRuntimeHandle(self, detail)

    async def _get_runtime_detail(self, id: str) -> SessionRuntimeDetail:
        response = await self._client.transport.get(
            self._client._build_url(f"/sandbox/{quote(str(id), safe='')}")
        )
        return SessionRuntimeDetail(**response.data)

    async def stop(self, id: str) -> BasicResponse:
        response = await self._client.transport.put(
            self._client._build_url(f"/session/{id}/stop")
        )
        return BasicResponse(**response.data)

    async def create_snapshot(self, id: str) -> CreateSessionSnapshotResponse:
        response = await self._client.transport.post(
            self._client._build_url(f"/session/{id}/snapshot"),
            data={},
        )
        return CreateSessionSnapshotResponse(**response.data)

    async def evaluate_captcha(
        self,
        id: str,
        params: Optional[
            Union[CaptchaEvaluationParamsDict, CaptchaEvaluationParams]
        ] = None,
    ) -> CaptchaEvaluationResponse:
        params_obj = params if params is not None else CaptchaEvaluationParams()
        response = await self._client.transport.post(
            self._client._build_url(f"/session/{id}/captcha/evaluate"),
            data=dump_request(params_obj, CaptchaEvaluationParams),
            timeout=max(
                self._client.timeout, CAPTCHA_EVALUATION_REQUEST_TIMEOUT_SECONDS
            ),
        )
        return CaptchaEvaluationResponse(**response.data)

    async def list(
        self,
        params: Optional[Union[SessionListParamsDict, SessionListParams]] = None,
    ) -> SessionListResponse:
        if params is None:
            params = SessionListParams()
        response = await self._client.transport.get(
            self._client._build_url("/sessions"),
            params=dump_request(params, SessionListParams),
        )
        return SessionListResponse(**response.data)

    async def get_active_sessions_count(self) -> GetActiveSessionsCountResponse:
        response = await self._client.transport.get(
            self._client._build_url("/sessions/active-count")
        )
        return GetActiveSessionsCountResponse(**response.data)

    async def get_recording(self, id: str) -> List[SessionRecording]:
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{id}/recording"), None, True
        )
        return [SessionRecording(**recording) for recording in response.data]

    async def get_recording_url(self, id: str) -> GetSessionRecordingUrlResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{id}/recording-url")
        )
        return GetSessionRecordingUrlResponse(**response.data)

    async def get_video_recording_url(
        self, id: str
    ) -> GetSessionVideoRecordingUrlResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{id}/video-recording-url")
        )
        return GetSessionVideoRecordingUrlResponse(**response.data)

    async def get_downloads_url(self, id: str) -> GetSessionDownloadsUrlResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/session/{id}/downloads-url")
        )
        return GetSessionDownloadsUrlResponse(**response.data)

    async def upload_file(
        self,
        id: str,
        file_input: Union[str, bytes, IO],
        file_name: Optional[str] = None,
    ) -> UploadFileResponse:
        """Upload a path or file object, or bytes with an explicit filename."""
        if isinstance(file_input, bytes) and not file_name:
            raise HyperbrowserError("file_name is required when uploading bytes")
        url = self._client._build_url(f"/session/{id}/uploads")
        if isinstance(file_input, str):
            with open(file_input, "rb") as file_obj:
                files = {"file": (file_name, file_obj) if file_name else file_obj}
                response = await self._client.transport.post(url, files=files)
        else:
            files = {"file": (file_name, file_input) if file_name else file_input}
            response = await self._client.transport.post(url, files=files)

        return UploadFileResponse(**response.data)

    async def extend_session(self, id: str, duration_minutes: int) -> BasicResponse:
        response = await self._client.transport.put(
            self._client._build_url(f"/session/{id}/extend-session"),
            data={"durationMinutes": duration_minutes},
        )
        return BasicResponse(**response.data)

    @overload
    async def update_profile_params(
        self, id: str, params: UpdateSessionProfileParamsDict
    ) -> BasicResponse: ...

    @overload
    async def update_profile_params(
        self, id: str, params: UpdateSessionProfileParams
    ) -> BasicResponse: ...

    @overload
    async def update_profile_params(self, id: str, params: bool) -> BasicResponse: ...

    @overload
    async def update_profile_params(
        self,
        id: str,
        params: None = None,
        *,
        persist_changes: bool,
    ) -> BasicResponse: ...

    async def update_profile_params(
        self,
        id: str,
        params: Union[
            UpdateSessionProfileParamsDict,
            UpdateSessionProfileParams,
            bool,
            None,
        ] = None,
        *,
        persist_changes: Optional[bool] = None,
    ) -> BasicResponse:
        params_obj: UpdateSessionProfileParams

        if isinstance(params, (UpdateSessionProfileParams, Mapping)):
            if persist_changes is not None:
                raise TypeError(
                    "Pass either UpdateSessionProfileParams as the second argument or persist_changes=bool, not both."
                )
            params_obj = coerce_request(params, UpdateSessionProfileParams)
        elif isinstance(params, bool):
            if persist_changes is not None:
                raise TypeError(
                    "Pass either a boolean as the second argument or persist_changes=bool, not both."
                )
            self._warn_update_profile_params_boolean_deprecated()
            params_obj = UpdateSessionProfileParams(persist_changes=params)
        elif params is None:
            if persist_changes is None:
                raise TypeError(
                    "update_profile_params() requires either UpdateSessionProfileParams or persist_changes=bool."
                )
            self._warn_update_profile_params_boolean_deprecated()
            params_obj = UpdateSessionProfileParams(persist_changes=persist_changes)
        else:
            raise TypeError(
                "update_profile_params() requires either UpdateSessionProfileParams or a boolean persist_changes."
            )

        response = await self._client.transport.put(
            self._client._build_url(f"/session/{id}/update"),
            data={
                "type": "profile",
                "params": dump_request(params_obj, UpdateSessionProfileParams),
            },
        )
        return BasicResponse(**response.data)

    async def update_proxy_params(
        self,
        id: str,
        params: Union[UpdateSessionProxyParamsDict, UpdateSessionProxyParams],
    ) -> BasicResponse:
        response = await self._client.transport.put(
            self._client._build_url(f"/session/{id}/update"),
            data={
                "type": "proxy",
                "params": dump_request(params, UpdateSessionProxyParams),
            },
        )
        return BasicResponse(**response.data)

    async def update_screen_size(
        self,
        id: str,
        params: Union[UpdateSessionScreenParamsDict, UpdateSessionScreenParams],
    ) -> BasicResponse:
        response = await self._client.transport.put(
            self._client._build_url(f"/session/{id}/update"),
            data={
                "type": "screen",
                "params": dump_request(params, UpdateSessionScreenParams),
            },
        )
        return BasicResponse(**response.data)

    async def start_captcha_solving(
        self,
        id: str,
        params: Optional[
            Union[
                UpdateSessionSolveCaptchasParamsDict,
                UpdateSessionSolveCaptchasParams,
            ]
        ] = None,
    ) -> UpdateSessionSolveCaptchasResponse:
        params_obj = (
            params if params is not None else UpdateSessionSolveCaptchasParams()
        )
        response = await self._client.transport.put(
            self._client._build_url(f"/session/{id}/update"),
            data={
                "type": "solveCaptchas",
                "params": {
                    "enabled": True,
                    **dump_request(params_obj, UpdateSessionSolveCaptchasParams),
                },
            },
        )
        return UpdateSessionSolveCaptchasResponse(**response.data)

    async def stop_captcha_solving(self, id: str) -> UpdateSessionSolveCaptchasResponse:
        response = await self._client.transport.put(
            self._client._build_url(f"/session/{id}/update"),
            data={
                "type": "solveCaptchas",
                "params": {
                    "enabled": False,
                },
            },
        )
        return UpdateSessionSolveCaptchasResponse(**response.data)

    def _warn_update_profile_params_boolean_deprecated(self) -> None:
        if SessionManager._has_warned_update_profile_params_boolean_deprecated:
            return
        SessionManager._has_warned_update_profile_params_boolean_deprecated = True
        warnings.warn(
            "[DEPRECATED] update_profile_params(id, bool) will be removed; pass an UpdateSessionProfileParams object instead.",
            DeprecationWarning,
            stacklevel=3,
        )
