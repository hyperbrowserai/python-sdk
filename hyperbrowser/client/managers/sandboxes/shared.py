import base64
import collections.abc
import inspect
import posixpath
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Union
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx
from websockets.sync.client import connect as _sync_ws_connect

from ..._request import coerce_request, dump_request
from ....exceptions import HyperbrowserError
from ....models.sandbox import (
    SandboxExecParams,
    SandboxFileInfo,
    SandboxFileWriteEntry,
    SandboxFileWriteInfo,
    SandboxTerminalStatus,
)
from ....sandbox_common import (
    RUNTIME_SESSION_REFRESH_BUFFER_MS,
    normalize_network_error,
    parse_error_payload,
    runtime_base_url_session_id,
)
from ....models.secret import OnePasswordSource, SecretReference
from ....models.vault import VaultReference
from ....types import (
    OnePasswordSource as OnePasswordSourceDict,
    VaultReference as VaultReferenceDict,
    SecretReference as SecretReferenceDict,
    SandboxExecParams as SandboxExecParamsDict,
    SandboxFileWriteEntry as SandboxFileWriteEntryDict,
)

# Environment variable name to secret: a name, or a reference as a mapping or
# model. A missing version means the latest.
SecretReferences = Dict[str, Union[str, SecretReferenceDict, SecretReference]]
# Fields of a 1Password vault, as a mapping or model.
OnePasswordSourceInput = Union[OnePasswordSourceDict, OnePasswordSource]
# A vault's name, or the reference vaults.unwrap() returns.
VaultSourceInput = Union[str, VaultReferenceDict, VaultReference]

DEFAULT_WATCH_TIMEOUT_MS = 60_000
# The receiver sends process SSE keepalives every 15 seconds.
PROCESS_STREAM_IDLE_TIMEOUT_SECONDS = 60.0
SHELL_SAFE_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_@%+=:,./-]+$")


def _copy_model(model):
    return model.model_copy(deep=True)


def _is_replayable_http_content(content) -> bool:
    if content is None:
        return True
    if isinstance(content, (bytes, bytearray, memoryview, str)):
        return True
    if hasattr(content, "read"):
        return False
    if hasattr(content, "__aiter__"):
        return False
    if isinstance(content, collections.abc.Iterator):
        return False
    try:
        iter(content)
    except TypeError:
        return True
    return True


def _quote_shell_token(token: str) -> str:
    if token == "":
        return "''"
    if SHELL_SAFE_TOKEN_PATTERN.fullmatch(token):
        return token
    return "'" + token.replace("'", "'\"'\"'") + "'"


def _normalize_legacy_process_fields(params: SandboxExecParams) -> SandboxExecParams:
    updates = {}

    if params.args:
        updates["command"] = " ".join(
            _quote_shell_token(token) for token in [params.command, *params.args]
        )

    if params.args is not None:
        updates["args"] = None

    if params.use_shell is not None:
        updates["use_shell"] = None

    return params.model_copy(update=updates) if updates else params


def _normalize_exec_params(
    input: Union[SandboxExecParamsDict, SandboxExecParams, str],
    *,
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    timeout_ms: Optional[int] = None,
    timeout_sec: Optional[int] = None,
    run_as: Optional[str] = None,
    secrets: Optional[SecretReferences] = None,
    vault: Optional[VaultSourceInput] = None,
    one_password: Optional[OnePasswordSourceInput] = None,
) -> SandboxExecParams:
    if isinstance(input, str):
        params = SandboxExecParams(command=input)
    else:
        params = coerce_request(input, SandboxExecParams, name="input")

    updates = {}
    if cwd is not None:
        updates["cwd"] = cwd
    if env is not None:
        updates["env"] = env
    if timeout_ms is not None:
        updates["timeout_ms"] = timeout_ms
    if timeout_sec is not None:
        updates["timeout_sec"] = timeout_sec
    if run_as is not None:
        updates["run_as"] = run_as
    if secrets is not None:
        # Validated through the model so plain names become references.
        updates["secrets"] = SandboxExecParams.model_validate(
            {"command": params.command, "secrets": secrets}
        ).secrets
    if vault is not None:
        updates["vault"] = SandboxExecParams.model_validate(
            {"command": params.command, "vault": vault}
        ).vault
    if one_password is not None:
        updates["one_password"] = SandboxExecParams.model_validate(
            {"command": params.command, "one_password": one_password}
        ).one_password

    normalized = params.model_copy(update=updates) if updates else params
    if normalized.uses_secrets and normalized.use_shell is not None:
        # The control API's start has no such option; don't drop it silently.
        raise HyperbrowserError(
            "use_shell is not supported when starting a process with secrets",
            code="secrets_unsupported",
        )
    return _normalize_legacy_process_fields(normalized)


def _runtime_process_payload(params: SandboxExecParams) -> Dict[str, object]:
    """The runtime start payload; secrets only go through the control API."""
    return dump_request(
        params.model_copy(
            update={"secrets": None, "vault": None, "one_password": None}
        ),
        SandboxExecParams,
    )


def _secret_process_payload(params: SandboxExecParams) -> Dict[str, object]:
    """The control API's process start payload, which accepts only these fields."""
    secrets = params.secrets or {}
    env = params.env or {}
    overlap = sorted(set(env) & set(secrets))
    if overlap:
        raise HyperbrowserError(
            "Each environment variable must come from either env or secrets, "
            f"not both: {', '.join(overlap)}",
            code="invalid_secret_reference",
        )
    timeout_ms = params.timeout_ms
    if params.timeout_sec is not None and params.timeout_sec > 0:
        timeout_ms = params.timeout_sec * 1000
    payload: Dict[str, object] = {
        "command": params.command,
        "cwd": params.cwd,
        "env": params.env,
        "timeoutMs": timeout_ms,
        "runAs": params.run_as,
        # A vault or one_password alone needs no secrets member.
        "secrets": {
            name: reference.model_dump(exclude_none=True)
            for name, reference in secrets.items()
        }
        if secrets or (params.vault is None and params.one_password is None)
        else None,
        "vault": params.vault
        if params.vault is None or isinstance(params.vault, str)
        else params.vault.model_dump(exclude_none=True),
        "onePassword": params.one_password.model_dump(exclude_none=True)
        if params.one_password is not None
        else None,
    }
    return {key: value for key, value in payload.items() if value is not None}


def _resolve_sandbox_runtime_session_host(runtime, base_url) -> str:
    session_id_from_base_path = runtime_base_url_session_id(base_url.path)
    if session_id_from_base_path and base_url.hostname:
        return f"{session_id_from_base_path}.{base_url.hostname}"

    runtime_host = str(getattr(runtime, "host", "") or "").strip()
    if runtime_host:
        parsed_host = urlsplit(runtime_host)
        if parsed_host.hostname:
            session_id_from_host_path = runtime_base_url_session_id(parsed_host.path)
            if session_id_from_host_path:
                return f"{session_id_from_host_path}.{parsed_host.hostname}"
            return parsed_host.hostname
        return runtime_host

    return base_url.hostname or ""


def _build_sandbox_exposed_url(runtime, port: int) -> str:
    if runtime is None:
        raise HyperbrowserError(
            "Sandbox runtime is not ready; call wait_until_ready() first",
            code="sandbox_not_ready",
            status_code=409,
            service="runtime",
        )
    parsed = urlsplit(runtime.base_url)
    session_host = _resolve_sandbox_runtime_session_host(runtime, parsed)
    if not session_host:
        return runtime.base_url

    exposed_host = f"{port}-{session_host}"
    netloc = exposed_host
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    if parsed.username:
        credentials = parsed.username
        if parsed.password:
            credentials = f"{credentials}:{parsed.password}"
        netloc = f"{credentials}@{netloc}"

    return urlunsplit((parsed.scheme, netloc, "/", "", ""))


def _expires_within_buffer(expires_at: Optional[datetime]) -> bool:
    if expires_at is None:
        return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    threshold = datetime.now(timezone.utc) + timedelta(
        milliseconds=RUNTIME_SESSION_REFRESH_BUFFER_MS
    )
    return expires_at <= threshold


def _build_query_path(path: str, params: Optional[Dict[str, object]] = None) -> str:
    if not params:
        return path

    filtered = []
    for key, value in params.items():
        if value is None:
            continue
        filtered.append((key, str(value)))

    if not filtered:
        return path

    return f"{path}?{urlencode(filtered)}"


# websockets 17.1 deprecates calling the synchronous connect() outside a with block unless it is
# passed legacy=True; earlier releases take no such argument.
SYNC_WEBSOCKET_CONNECT_OPTIONS: Dict[str, bool] = (
    {"legacy": True}
    if "legacy" in inspect.signature(_sync_ws_connect).parameters
    else {}
)


def _normalize_websocket_error(error: BaseException) -> HyperbrowserError:
    if isinstance(error, HyperbrowserError):
        return error

    response = getattr(error, "response", None)
    if response is not None:
        status_code = getattr(response, "status_code", None)
        headers = getattr(response, "headers", {}) or {}
        body = getattr(response, "body", b"")
        if isinstance(body, memoryview):
            body = body.tobytes()
        if isinstance(body, bytearray):
            body = bytes(body)
        if isinstance(body, bytes):
            raw_text = body.decode("utf-8", errors="replace")
        elif isinstance(body, str):
            raw_text = body
        else:
            raw_text = ""

        message, code, details = parse_error_payload(
            raw_text,
            f"Runtime websocket request failed: {status_code or 0}",
        )
        request_id = None
        if isinstance(headers, dict):
            request_id = headers.get("x-request-id") or headers.get("request-id")
        else:
            request_id = headers.get("x-request-id") or headers.get("request-id")

        return HyperbrowserError(
            message,
            status_code=status_code,
            code=code,
            request_id=request_id,
            retryable=bool(status_code in {429, 502, 503, 504}),
            service="runtime",
            details=details,
            cause=error,
            original_error=error if isinstance(error, Exception) else None,
        )

    status_code = getattr(error, "status_code", None)
    headers = getattr(error, "headers", None)
    if status_code is not None:
        request_id = None
        if headers is not None:
            request_id = headers.get("x-request-id") or headers.get("request-id")
        return HyperbrowserError(
            f"Runtime websocket request failed: {status_code}",
            status_code=status_code,
            request_id=request_id,
            retryable=bool(status_code in {429, 502, 503, 504}),
            service="runtime",
            cause=error,
            original_error=error if isinstance(error, Exception) else None,
        )

    return normalize_network_error(
        error,
        "runtime",
        "Unknown runtime websocket error",
    )


def _normalize_file_type(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return "dir" if value in {"dir", "directory"} else "file"


def _normalize_file_info(entry: Dict[str, object]) -> SandboxFileInfo:
    normalized = dict(entry)
    normalized["type"] = _normalize_file_type(normalized.get("type"))
    return SandboxFileInfo(**normalized)


def _normalize_write_info(entry: Dict[str, object]) -> SandboxFileWriteInfo:
    normalized = dict(entry)
    normalized["type"] = _normalize_file_type(normalized.get("type"))
    return SandboxFileWriteInfo(**normalized)


def _normalize_event_type(operation: str) -> Optional[str]:
    lower = operation.lower()
    if "chmod" in lower:
        return "chmod"
    if "create" in lower:
        return "create"
    if "remove" in lower or "delete" in lower:
        return "remove"
    if "rename" in lower:
        return "rename"
    if "write" in lower:
        return "write"
    return None


def _relative_watch_name(root: str, absolute_path: str) -> str:
    relative = posixpath.relpath(absolute_path, root)
    if relative in {"", "."}:
        return posixpath.basename(absolute_path)
    return relative


def _encode_write_data(data: Union[str, bytes, bytearray]) -> Dict[str, str]:
    if isinstance(data, str):
        return {
            "data": data,
            "encoding": "utf8",
        }
    return {
        "data": base64.b64encode(bytes(data)).decode("ascii"),
        "encoding": "base64",
    }


def _encode_batch_write_entry(
    entry: Union[SandboxFileWriteEntryDict, SandboxFileWriteEntry],
) -> Dict[str, object]:
    normalized = coerce_request(entry, SandboxFileWriteEntry, name="entry")
    if isinstance(normalized.data, str):
        encoding = normalized.encoding or "utf8"
        if encoding not in {"utf8", "base64"}:
            raise ValueError("encoding should be one of: utf8, base64")
        payload: Dict[str, object] = {
            "path": normalized.path,
            "data": normalized.data,
            "encoding": encoding,
        }
    else:
        if normalized.encoding not in {None, "base64"}:
            raise ValueError("encoding must be base64 when data is bytes")
        payload = {
            "path": normalized.path,
            "data": base64.b64encode(bytes(normalized.data)).decode("ascii"),
            "encoding": "base64",
        }

    if normalized.append is not None:
        payload["append"] = normalized.append
    if normalized.mode is not None:
        payload["mode"] = normalized.mode
    return payload


def _normalize_terminal_output_chunk(entry: Dict[str, object]) -> Dict[str, object]:
    raw = base64.b64decode(entry["data"])
    return {
        "seq": entry["seq"],
        "data": raw.decode("utf-8", errors="replace"),
        "raw": raw,
        "timestamp": entry["timestamp"],
    }


def _normalize_terminal_status(entry: Dict[str, object]) -> SandboxTerminalStatus:
    normalized = dict(entry)
    output = normalized.get("output")
    if isinstance(output, list):
        normalized["output"] = [
            _normalize_terminal_output_chunk(chunk)
            for chunk in output
            if isinstance(chunk, dict)
        ]
    return SandboxTerminalStatus(**normalized)


def without_body(response: httpx.Response) -> httpx.Response:
    """The same response, for when its body could not be read."""
    headers = response.headers.copy()
    for name in ("content-encoding", "content-length", "transfer-encoding"):
        headers.pop(name, None)
    return httpx.Response(
        response.status_code, headers=headers, request=response.request
    )
