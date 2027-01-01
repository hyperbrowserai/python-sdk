from typing import Callable, Optional

from ..config import ClientConfig
from ..transport.runtime_http import RuntimeHTTP
from ..transport.sync import SyncTransport
from .base import HyperbrowserBase
from .managers.sync_manager.web import WebManager
from .managers.sync_manager.agents import Agents
from .managers.sync_manager.crawl import CrawlManager
from .managers.sync_manager.extension import ExtensionManager
from .managers.sync_manager.extract import ExtractManager
from .managers.sync_manager.profile import ProfileManager
from .managers.sync_manager.sandbox import SandboxManager
from .managers.sync_manager.secret import SecretManager
from .managers.sync_manager.vault import VaultManager
from .managers.sync_manager.scrape import ScrapeManager
from .managers.sync_manager.session import SessionManager
from .managers.sync_manager.team import TeamManager
from .managers.sync_manager.computer_action import ComputerActionManager
from .managers.sync_manager.volume import VolumeManager


class Hyperbrowser(HyperbrowserBase):
    """Synchronous Hyperbrowser client"""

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
            SyncTransport,
            config,
            api_key,
            base_url,
            runtime_proxy_override,
            workload_identity_rule_id,
            get_identity_token,
        )
        self.timeout = timeout or 30
        self.transport.client.timeout = timeout
        self.runtime_http = RuntimeHTTP()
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

    def close(self) -> None:
        try:
            self.runtime_http.close()
        finally:
            self.transport.close()
