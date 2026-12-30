import asyncio
import json
import math
import random
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from .exceptions import HyperbrowserError, HyperbrowserService

RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
GET_RETRY_MAX_ATTEMPTS = 3
GET_RETRY_INITIAL_DELAY_SECONDS = 0.25
GET_RETRY_MAX_DELAY_SECONDS = 1.0
RUNTIME_SESSION_REFRESH_BUFFER_MS = 60_000
# Codes that retrying can't fix when the server sends no retryable flag. The
# server sends SECRETS_NOT_CONFIGURED as a 503 without one.
NON_RETRYABLE_ERROR_CODES = frozenset(
    {
        "SECRETS_ADMIN_REQUIRED",
        "SECRETS_NOT_CONFIGURED",
        "SECRET_KEY_UNAVAILABLE",
        "SECRET_DECRYPT_FAILED",
        "SECRET_ENVELOPE_INVALID",
        "SECRET_VALUE_INVALID",
    }
)


@dataclass(frozen=True)
class RuntimeConnection:
    sandbox_id: str
    base_url: str
    token: str


@dataclass(frozen=True)
class RuntimeTransportTarget:
    url: str
    host_header: Optional[str] = None
    connect_host: Optional[str] = None
    connect_port: Optional[int] = None


def get_request_id(response: httpx.Response) -> Optional[str]:
    return response.headers.get("x-request-id") or response.headers.get("request-id")


def is_retryable_network_error(error: BaseException) -> bool:
    return isinstance(
        error,
        (
            httpx.TimeoutException,
            httpx.NetworkError,
            httpx.RemoteProtocolError,
            httpx.ProxyError,
            httpx.ReadError,
            httpx.WriteError,
            httpx.PoolTimeout,
        ),
    )


def should_retry_get(
    method: str,
    error: HyperbrowserError,
    failed_attempt: int,
) -> bool:
    return (
        method.upper() == "GET"
        and error.retryable
        and failed_attempt < GET_RETRY_MAX_ATTEMPTS
    )


def get_retry_delay_seconds(failed_attempt: int) -> float:
    maximum_delay = min(
        GET_RETRY_INITIAL_DELAY_SECONDS * (2 ** (failed_attempt - 1)),
        GET_RETRY_MAX_DELAY_SECONDS,
    )
    return random.uniform(maximum_delay / 2, maximum_delay)


SERVER_ERROR_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$")


def error_payload_code(payload: Any) -> Optional[str]:
    """Return the API's machine code from an error body.

    Some routes send the code as ``error`` next to a message, for example
    ``API_KEY_SCOPE_DENIED``.
    """
    if not isinstance(payload, dict):
        return None
    code = payload.get("code")
    if isinstance(code, str) and code.strip():
        return code
    error = payload.get("error")
    if (
        payload.get("message")
        and isinstance(error, str)
        and SERVER_ERROR_CODE_PATTERN.match(error)
    ):
        return error
    return None


def error_payload_retryable(payload: Any, status_code: int) -> bool:
    """Prefer the server's ``retryable`` flag over the status-code default.

    Without a flag, codes that retrying can't fix are not retryable.
    """
    if isinstance(payload, dict) and isinstance(payload.get("retryable"), bool):
        return payload["retryable"]
    if error_payload_code(payload) in NON_RETRYABLE_ERROR_CODES:
        return False
    return status_code in RETRYABLE_STATUS_CODES


def error_payload_message(payload: Any, message: str) -> str:
    """Add the context a control API error body names to its message.

    A failed create may leave a sandbox to stop, and a secret error names
    which of several secrets could not be used. Only messages the body sent
    get context.
    """
    if not isinstance(payload, dict) or not (
        payload.get("message") or payload.get("error")
    ):
        return message
    sandbox_id = payload.get("sandboxId")
    if isinstance(sandbox_id, str) and sandbox_id.strip():
        message = f"{message} (sandbox {sandbox_id.strip()})"
    secret = payload.get("details")
    if isinstance(secret, dict):
        env = secret.get("env")
        if isinstance(env, str) and env.strip():
            message = (
                f"{message} ({env.strip()}: secret {secret.get('secretId')}, "
                f"version {secret.get('version')})"
            )
    return message


def parse_error_payload(
    raw_text: str, fallback_message: str
) -> Tuple[str, Optional[str], Any]:
    message, code, details, _ = _parse_error_payload(raw_text, fallback_message)
    return message, code, details


DEFAULT_CREATE_WAIT_SECONDS = 180.0
# The first sandbox on a new worker starts slowest. A client that gives up before
# the answer loses the ID of a running sandbox.
WAITED_CREATE_TIMEOUT_SECONDS = 120.0


def start_stopwatch() -> Callable[[], float]:
    """Return a function that tells how many seconds have passed since now.

    The wall clock can be set back, and the monotonic clock can stand still while
    a computer sleeps, so the one that moved further counts.
    """
    wall, monotonic = time.time(), time.monotonic()
    return lambda: max(time.time() - wall, time.monotonic() - monotonic)


def worker_wait_seconds(error: HyperbrowserError) -> Optional[float]:
    """How long to wait before creating again, if no worker has room yet.

    The API sends both ``retryable`` and ``Retry-After`` only when it created
    nothing. The 429 of the session limit has neither.
    """
    if (
        error.status_code != 429
        or not isinstance(error.details, dict)
        or error.details.get("retryable") is not True
    ):
        return None
    try:
        seconds = float(error.response.headers["Retry-After"])
    except (AttributeError, KeyError, ValueError):
        return None
    if not 0 < seconds < math.inf:
        return None
    # Never sooner than asked, and spread clients that were refused together.
    return seconds * random.uniform(1, 1.25)


def _parse_error_payload(
    raw_text: str, fallback_message: str
) -> Tuple[str, Optional[str], Any, Optional[json.JSONDecodeError]]:
    if not raw_text:
        return (
            fallback_message,
            None,
            None,
            json.JSONDecodeError("Empty response body", raw_text, 0),
        )

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as error:
        return raw_text, None, raw_text, error

    if isinstance(parsed, dict):
        message = parsed.get("message") or parsed.get("error") or fallback_message
        return message, error_payload_code(parsed), parsed, None

    return fallback_message, None, parsed, None


def ensure_response_ok(
    response: httpx.Response,
    service: HyperbrowserService,
    default_message: Optional[str] = None,
) -> httpx.Response:
    if response.is_success:
        return response

    fallback = default_message or (
        f"Request failed: {response.status_code} {response.reason_phrase}"
    )
    message, code, details, decode_error = _parse_error_payload(response.text, fallback)
    if service == "control":
        message = error_payload_message(details, message)
    raise HyperbrowserError(
        message,
        status_code=response.status_code,
        response=response,
        code=code,
        request_id=get_request_id(response),
        # The control API knows when a failure is safe to retry; vm-service's
        # proxy marks its own gateway errors non-retryable whatever the cause,
        # so runtime requests keep the status-code default.
        retryable=(
            error_payload_retryable(details, response.status_code)
            if service == "control"
            else response.status_code in RETRYABLE_STATUS_CODES
        ),
        service=service,
        details=details,
        cause=decode_error,
    )


def parse_json_response(
    response: httpx.Response,
    service: HyperbrowserService,
    default_message: str = "Failed to parse JSON response",
) -> Any:
    if not response.content:
        return {}

    try:
        return response.json()
    except json.JSONDecodeError as error:
        raise HyperbrowserError(
            default_message,
            status_code=response.status_code,
            response=response,
            request_id=get_request_id(response),
            retryable=False,
            service=service,
            cause=error,
        )


def has_scheme(value: str) -> bool:
    return "://" in value


def runtime_base_url_session_id(runtime_base_url: str) -> Optional[str]:
    parsed_base_url = urlsplit(runtime_base_url.strip())
    segments = [
        segment
        for segment in parsed_base_url.path.strip().strip("/").split("/")
        if segment
    ]
    if len(segments) < 2 or segments[0] != "sandbox" or not segments[1].strip():
        return None
    return segments[1].strip()


def should_prepend_sandbox_to_runtime_api(runtime_base_url: str) -> bool:
    return runtime_base_url_session_id(runtime_base_url) is None


def normalize_runtime_api_path(pathname: str, prepend_sandbox: bool) -> str:
    trimmed = pathname.strip()
    if trimmed == "":
        return "/sandbox" if prepend_sandbox else "/"

    absolute = trimmed if trimmed.startswith("/") else f"/{trimmed}"
    if prepend_sandbox:
        if absolute == "/sandbox" or absolute.startswith("/sandbox/"):
            return absolute
        return f"/sandbox{absolute}"

    if absolute == "/sandbox":
        return "/"
    if absolute.startswith("/sandbox/"):
        return f"/{absolute[len('/sandbox/') :]}"
    return absolute


def normalize_runtime_relative_path(base_url: str, path: str) -> str:
    trimmed = path.strip()
    if trimmed == "":
        return ""

    parsed_path = urlsplit(trimmed)
    prepend_sandbox = should_prepend_sandbox_to_runtime_api(base_url)
    normalized_path = normalize_runtime_api_path(parsed_path.path, prepend_sandbox)
    relative_path = normalized_path.lstrip("/")
    return urlunsplit(("", "", relative_path, parsed_path.query, parsed_path.fragment))


def resolve_runtime_transport_target(
    base_url: str,
    path: str,
    runtime_proxy_override: Optional[str] = None,
) -> RuntimeTransportTarget:
    normalized_base = base_url if base_url.endswith("/") else f"{base_url}/"
    url = urljoin(normalized_base, normalize_runtime_relative_path(base_url, path))

    if not runtime_proxy_override:
        return RuntimeTransportTarget(url=url)

    override_raw = (
        runtime_proxy_override
        if has_scheme(runtime_proxy_override)
        else f"{urlsplit(url).scheme}://{runtime_proxy_override}"
    )
    original = urlsplit(url)
    override = urlsplit(override_raw)
    rewritten = urlunsplit(
        (
            override.scheme or original.scheme,
            override.netloc or original.netloc,
            original.path,
            original.query,
            original.fragment,
        )
    )
    runtime_host = urlsplit(base_url).netloc
    return RuntimeTransportTarget(url=rewritten, host_header=runtime_host)


def to_websocket_transport_target(
    base_url: str,
    path: str,
    runtime_proxy_override: Optional[str] = None,
) -> RuntimeTransportTarget:
    normalized_base = base_url if base_url.endswith("/") else f"{base_url}/"
    url = urljoin(normalized_base, normalize_runtime_relative_path(base_url, path))
    parts = urlsplit(url)
    scheme = parts.scheme
    if scheme == "https":
        scheme = "wss"
    elif scheme == "http":
        scheme = "ws"
    websocket_url = urlunsplit(
        (scheme, parts.netloc, parts.path, parts.query, parts.fragment)
    )

    if not runtime_proxy_override:
        return RuntimeTransportTarget(url=websocket_url)

    override = urlsplit(
        runtime_proxy_override
        if has_scheme(runtime_proxy_override)
        else f"{parts.scheme}://{runtime_proxy_override}"
    )
    connect_port = override.port
    if connect_port is None:
        if override.scheme in {"https", "wss"}:
            connect_port = 443
        elif override.scheme in {"http", "ws"}:
            connect_port = 80

    return RuntimeTransportTarget(
        url=websocket_url,
        connect_host=override.hostname,
        connect_port=connect_port,
    )


def request_context(method: Optional[str], path_or_url: Optional[str]) -> str:
    """Render "[POST /sandbox]" for error messages.

    Accepts either a bare path or a full URL. The query string is dropped so
    request parameters never reach error text or logs.
    """
    normalized_method = (method or "").strip().upper()
    raw_target = (path_or_url or "").strip()
    normalized_path = urlsplit(raw_target).path or raw_target.split("?", 1)[0]
    if normalized_method and normalized_path:
        return f"[{normalized_method} {normalized_path}]"
    if normalized_path:
        return f"[{normalized_path}]"
    return f"[{normalized_method}]" if normalized_method else ""


def describe_network_error(
    error: BaseException,
    default_message: str,
    context: str = "",
) -> str:
    suffix = f" {context}" if context else ""
    detail = str(error).strip()
    if detail:
        return f"{detail}{suffix}"
    # Several httpx transport exceptions are raised with no arguments, so str()
    # is empty and the caller's fallback alone would not say which one failed.
    name = type(error).__name__
    base = f"{default_message} ({name})" if default_message else name
    return f"{base}{suffix}"


def normalize_network_error(
    error: BaseException,
    service: HyperbrowserService,
    default_message: str,
    context: str = "",
) -> HyperbrowserError:
    if isinstance(error, HyperbrowserError):
        return error
    if not isinstance(error, Exception) or isinstance(error, asyncio.CancelledError):
        # CancelledError, KeyboardInterrupt and SystemExit are control flow, not
        # transport failures. Callers catch BaseException around their requests,
        # so wrapping these would strand the cancellation and report a request
        # the caller itself abandoned as a network error.
        raise error

    return HyperbrowserError(
        describe_network_error(error, default_message, context),
        retryable=is_retryable_network_error(error),
        service=service,
        cause=error,
        original_error=error if isinstance(error, Exception) else None,
    )


def build_headers(
    token: str,
    extra_headers: Optional[Dict[str, str]] = None,
    host_header: Optional[str] = None,
) -> Dict[str, str]:
    headers: Dict[str, str] = {
        "Authorization": f"Bearer {token}",
    }
    if extra_headers:
        for key, value in extra_headers.items():
            if value is not None:
                headers[key] = str(value)
    if host_header and "Host" not in headers and "host" not in headers:
        headers["Host"] = host_header
    return headers
