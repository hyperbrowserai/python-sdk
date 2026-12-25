"""Vault request rules shared by the sync and async clients."""

import time
from typing import Any, Dict, Optional
from urllib.parse import quote

from .client._request import coerce_request
from .exceptions import HyperbrowserError
from .models.vault import (
    CollectionLink,
    CreateVaultParams,
    StoredEntry,
    UpdateVaultParams,
)
from .secrets_common import invalid_request

# Failed checks in a row that end a wait for a collection link; each was
# already retried by the request itself.
MAX_LINK_POLL_FAILURES = 5


def _entry_body(entry: StoredEntry) -> Dict[str, Any]:
    # Only the request members: entries read from a vault also carry
    # secretId, which the API doesn't take.
    body: Dict[str, Any] = {"name": entry.name}
    if entry.version is not None:
        body["version"] = entry.version
    return body


def create_vault_body(params: Any) -> Dict[str, Any]:
    """Check a vault create request locally and return its JSON body."""
    request = coerce_request(params, CreateVaultParams)
    body: Dict[str, Any] = {"name": request.name}
    if request.description is not None:
        body["description"] = request.description
    if request.entries is not None:
        body["entries"] = {
            env: _entry_body(entry) for env, entry in request.entries.items()
        }
    return body


def update_vault_body(params: Any) -> Dict[str, Any]:
    """Check a vault update locally and return its JSON body.

    Members left out or ``None`` are not sent; an entry set to ``None`` is
    sent as ``null``, which removes that variable.
    """
    request = coerce_request(params, UpdateVaultParams)
    body: Dict[str, Any] = {}
    if request.description is not None:
        body["description"] = request.description
    if request.entries is not None:
        body["entries"] = {
            env: None if entry is None else _entry_body(entry)
            for env, entry in request.entries.items()
        }
    return body


def vault_not_found_error(key: str) -> HyperbrowserError:
    return HyperbrowserError(
        f'Vault "{key}" not found',
        status_code=404,
        code="VAULT_NOT_FOUND",
        retryable=False,
        service="control",
    )


def collection_link_path(link_id: str) -> str:
    link_id = link_id.strip() if isinstance(link_id, str) else ""
    if not link_id:
        raise invalid_request("A collection link ID is required")
    return f"/collection-links/{quote(link_id, safe='')}"


class CollectionLinkWait:
    """The rules for polling a collection link, shared by both clients."""

    def __init__(self, link_id: str, timeout: Optional[float], poll_interval: float):
        if timeout is not None and timeout < 0:
            raise invalid_request("timeout must not be negative")
        if poll_interval <= 0:
            raise invalid_request("poll_interval must be positive")
        self._link_id = link_id
        self._poll_interval = poll_interval
        self._deadline = None if timeout is None else time.monotonic() + timeout
        self._failures = 0

    def is_done(self, link: CollectionLink) -> bool:
        self._failures = 0
        return link.status != "pending"

    def is_fatal(self, error: HyperbrowserError) -> bool:
        """A wait can last hours, so a brief outage doesn't end it."""
        self._failures += 1
        return not error.retryable or self._failures >= MAX_LINK_POLL_FAILURES

    def next_delay(self) -> float:
        """Seconds until the next check; raises once the timeout has passed."""
        if self._deadline is None:
            return self._poll_interval
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise HyperbrowserError(
                f"Collection link {self._link_id} is still pending",
                code="wait_timeout",
                retryable=True,
                service="control",
            )
        return min(self._poll_interval, remaining)
