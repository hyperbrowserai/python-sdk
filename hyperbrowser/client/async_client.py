from typing import Callable, Optional

from ..config import ClientConfig
from ..transport.async_transport import AsyncTransport
from ..transport.runtime_http import AsyncRuntimeHTTP
from .base import HyperbrowserBase
from .managers.async_manager.web import WebManager
from .managers.async_manager.agents import Agents
from .managers.async_manager.crawl import CrawlManager
from .managers.async_manager.extension import ExtensionManager
from .managers.async_manager.extract import ExtractManager
from .managers.async_manager.profile import ProfileManager
from .managers.async_manager.sandbox import SandboxManager
from .managers.async_manager.secret import SecretManager
from .managers.async_manager.vault import VaultManager
from .managers.async_manager.scrape import ScrapeManager
from .managers.async_manager.session import SessionManager
from .managers.async_manager.team import TeamManager
from .managers.async_manager.computer_action import ComputerActionManager
from .managers.async_manager.volume import VolumeManager


class AsyncHyperbrowser(HyperbrowserBase):
    """Asynchronous Hyperbrowser client"""

    def __init__(
        self,
        config: Optional[ClientConfig] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = 30,
        runtime_proxy_override: Optional[str] = None,
        workload_identity_rule_id: Optional[str] = None,
        get_identity_token: Optional[Callable[[], str]] = None,
    ):
        super().__init__(
            AsyncTransport,
            config,
            api_key,
            base_url,
            runtime_proxy_override,
            workload_identity_rule_id,
            get_identity_token,
        )
        self.timeout = timeout or 30
        self.transport.client.timeout = timeout
        self.runtime_http = AsyncRuntimeHTTP()
        self.sessions = SessionManager(self)
        self.web = WebManager(self)
        self.scrape = ScrapeManager(self)
        self.crawl = CrawlManager(self)
        self.extract = ExtractManager(self)
        self.profiles = ProfileManager(self)
        self.extensions = ExtensionManager(self)
        self.agents = Agents(self)
        self.team = TeamManager(self)
        self.computer_action = ComputerActionManager(self)
        self.sandboxes = SandboxManager(self)
        self.volumes = VolumeManager(self)
        self.secrets = SecretManager(self)
        self.vaults = VaultManager(self)

    async def close(self) -> None:
        try:
            await self.runtime_http.close()
        finally:
            await self.transport.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
