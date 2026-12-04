from .browser_use import BrowserUseManager
from .cua import CuaManager
from .claude_computer_use import ClaudeComputerUseManager
from .hyper_agent import HyperAgentManager
from .gemini_computer_use import GeminiComputerUseManager
from .grok_computer_use import GrokComputerUseManager
from .jev_computer_use import JevComputerUseManager
from .meta_computer_use import MetaComputerUseManager
from .task import TaskManager


class Agents:
    def __init__(self, client):
        self.browser_use = BrowserUseManager(client)
        self.cua = CuaManager(client)
        self.claude_computer_use = ClaudeComputerUseManager(client)
        self.hyper_agent = HyperAgentManager(client)
        self.gemini_computer_use = GeminiComputerUseManager(client)
        self.grok_computer_use = GrokComputerUseManager(client)
        self.jev_computer_use = JevComputerUseManager(client)
        self.meta_computer_use = MetaComputerUseManager(client)
        self.task = TaskManager(client)
