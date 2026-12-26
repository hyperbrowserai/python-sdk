"""HTTP connections to sandbox runtimes, shared by all handles of a client."""

import asyncio
import os
import threading
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any, Dict, Optional

import httpx


def _client_options() -> Dict[str, Any]:
    return {
        # Long streams each hold a connection, so the total has no limit. Idle
        # connections close well before nginx's default of 75 seconds: a request
        # must not meet a connection that the server is closing.
        "limits": httpx.Limits(
            max_connections=None, max_keepalive_connections=100, keepalive_expiry=30.0
        ),
        # One client serves many sandboxes. Never carry a cookie between them.
        "cookies": CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
    }


class RuntimeHTTP:
    """Creates its client on first use, and again after close() or a fork."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._client: Optional[httpx.Client] = None
        self._pid: Optional[int] = None

    @property
    def client(self) -> httpx.Client:
        with self._lock:
            # A forked child must not write to its parent's sockets.
            if self._client is None or self._pid != os.getpid():
                self._client = httpx.Client(**_client_options())
                self._pid = os.getpid()
            return self._client

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.close()


class AsyncRuntimeHTTP:
    """Keeps one client per event loop, as connections cannot move between loops."""

    def __init__(self) -> None:
        self._clients: Dict[asyncio.AbstractEventLoop, httpx.AsyncClient] = {}

    @property
    def client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None:
            for other in list(self._clients):
                if other.is_closed():
                    self._clients.pop(other, None)
            client = self._clients[loop] = httpx.AsyncClient(**_client_options())
        return client

    async def close(self) -> None:
        """Close the running loop's connections."""
        client = self._clients.pop(asyncio.get_running_loop(), None)
        if client is not None:
            await client.aclose()
