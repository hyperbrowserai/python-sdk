from typing import Callable, Optional

from hyperbrowser.exceptions import HyperbrowserError
from ..config import ClientConfig
from ..transport.base import TransportStrategy
from ..workload_identity import WorkloadIdentityAuth
import os


class HyperbrowserBase:
    """Base class with shared functionality for sync/async clients"""

    def __init__(
        self,
        transport: TransportStrategy,
        config: Optional[ClientConfig] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        runtime_proxy_override: Optional[str] = None,
        workload_identity_rule_id: Optional[str] = None,
        get_identity_token: Optional[Callable[[], str]] = None,
    ):
        """What the caller passes wins over the environment, and an API key over
        a workload identity rule."""
        if config is None:
            config = ClientConfig(
                api_key=(
                    api_key
                    if api_key is not None
                    else ""
                    if workload_identity_rule_id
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
            )

        rule_id = workload_identity_rule_id or os.environ.get(
            "HYPERBROWSER_WORKLOAD_IDENTITY_RULE_ID"
        )
        if not config.api_key and not rule_id:
            raise HyperbrowserError("API key must be provided")

        self.config = config
        self.transport = transport(config.api_key)
        if not config.api_key and rule_id:
            self.transport.client.auth = WorkloadIdentityAuth(
                rule_id, config.base_url, get_identity_token
            )

    def _build_url(self, path: str) -> str:
        return f"{self.config.base_url}/api{path}"
