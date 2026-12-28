"""HTTP connections to sandbox runtimes, shared by all handles of a client."""

import asyncio
import os
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any, Dict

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
        # By process ID, as a forked child must not write to its parent's sockets.
        # There is no lock, because a child could inherit it locked.
        self._clients: Dict[int, httpx.Client] = {}
        # Changes at close(), so that a stream it ended is not resumed.
        self.epoch = 0

    @property
    def client(self) -> httpx.Client:
        pid = os.getpid()
        client = self._clients.get(pid)
        if client is None:
            for other in list(self._clients):
                if other != pid:
                    self._clients.pop(other, None)
            # Of two threads that get here, both use the client stored first.
            client = self._clients.setdefault(pid, httpx.Client(**_client_options()))
        return client

    def close(self) -> None:
        self.epoch += 1
        client = self._clients.pop(os.getpid(), None)
        if client is not None:
            client.close()


class AsyncRuntimeHTTP:
    """Keeps one client per event loop, as connections cannot move between loops."""

    def __init__(self) -> None:
        self._clients: Dict[asyncio.AbstractEventLoop, httpx.AsyncClient] = {}
        # Changes at close(), so that a stream it ended is not resumed.
        self.epoch = 0

    def _drop_closed_loops(self) -> None:
        # aclose() needs the client's own loop, which can no longer run. Python
        # closes the sockets when it frees the client.
        for loop in list(self._clients):
            if loop.is_closed():
                self._clients.pop(loop, None)

    @property
    def client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None:
            self._drop_closed_loops()
            client = self._clients[loop] = httpx.AsyncClient(**_client_options())
        return client

    async def close(self) -> None:
        """Close the running loop's connections, and drop those of closed loops."""
        self.epoch += 1
        self._drop_closed_loops()
        client = self._clients.pop(asyncio.get_running_loop(), None)
        if client is not None:
            await client.aclose()
