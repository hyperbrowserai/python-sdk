from typing import Any, Dict, Mapping

import httpx


def input_timeout(
    transport: Any, payload: Mapping[str, Any]
) -> Dict[str, httpx.Timeout]:
    """Request options that extend the timeout for human-like or delayed input.

    The request must outlive the input, or the client would give up while it still
    runs. Other actions, and a client without a read timeout, are left alone.
    """
    if not payload.get("smooth") and payload.get("delayMs") is None:
        return {}
    timeout = transport.client.timeout
    if timeout.read is None:
        return {}
    # Up to 10 seconds for a pointer move, and 2 for each character or drag point.
    steps = len(payload.get("text") or payload.get("path") or "")
    # The session refuses input that it estimates at over 15 minutes.
    extra = min(10 + steps * 2, 20 * 60)
    return {
        "timeout": httpx.Timeout(
            connect=timeout.connect,
            read=timeout.read + extra,
            write=timeout.write,
            pool=timeout.pool,
        )
    }
