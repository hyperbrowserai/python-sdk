import os
import ssl
from typing import Optional, Type

from hyperbrowser.exceptions import HyperbrowserError
from ..config import ClientConfig
from ..tls import TLSHandshakeCallback, TLSPolicyInput
from ..transport.base import TransportStrategy


class HyperbrowserBase:
    """Base class with shared functionality for sync/async clients"""

    def __init__(
        self,
        transport: Type[TransportStrategy],
        config: Optional[ClientConfig] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        runtime_proxy_override: Optional[str] = None,
        tls_policy: Optional[TLSPolicyInput] = None,
        log_tls: Optional[bool] = None,
        on_tls_handshake: Optional[TLSHandshakeCallback] = None,
        ssl_context: Optional[ssl.SSLContext] = None,
    ):
        if config is None:
            config = ClientConfig(
                api_key=(
                    api_key
                    if api_key is not None
                    else os.environ.get("HYPERBROWSER_API_KEY", "")
                ),
                base_url=(
                    base_url
                    if base_url is not None
                    else os.environ.get(
                        "HYPERBROWSER_BASE_URL", "https://api.hyperbrowser.ai"
                    )
                ),
                runtime_proxy_override=runtime_proxy_override,
                tls_policy=tls_policy,
                log_tls=log_tls,
                on_tls_handshake=on_tls_handshake,
                ssl_context=ssl_context,
            )
        else:
            if tls_policy is not None:
                config.tls_policy = tls_policy
            if log_tls is not None:
                config.log_tls = log_tls
            if on_tls_handshake is not None:
                config.on_tls_handshake = on_tls_handshake
            if ssl_context is not None:
                config.ssl_context = ssl_context

        if not config.api_key:
            raise HyperbrowserError("API key must be provided")

        self.config = config
        self.transport = transport(
            config.api_key,
            tls_policy=config.tls_policy,
            ssl_context=config.ssl_context,
            log_tls=config.log_tls,
            on_tls_handshake=config.on_tls_handshake,
        )

    def _build_url(self, path: str) -> str:
        return f"{self.config.base_url}/api{path}"
