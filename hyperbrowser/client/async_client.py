import ssl
from typing import Optional

from ..config import ClientConfig
from ..tls import TLSHandshakeCallback, TLSPolicyInput
from ..transport.async_transport import AsyncTransport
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

    transport: AsyncTransport

    def __init__(
        self,
        config: Optional[ClientConfig] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = 30,
        runtime_proxy_override: Optional[str] = None,
        tls_policy: Optional[TLSPolicyInput] = None,
        log_tls: Optional[bool] = None,
        on_tls_handshake: Optional[TLSHandshakeCallback] = None,
        ssl_context: Optional[ssl.SSLContext] = None,
    ):
        super().__init__(
            AsyncTransport,
            config,
            api_key,
            base_url,
            runtime_proxy_override,
            tls_policy=tls_policy,
            log_tls=log_tls,
            on_tls_handshake=on_tls_handshake,
            ssl_context=ssl_context,
        )
        self.timeout = timeout or 30
        self.transport.client.timeout = timeout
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
        await self.transport.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
