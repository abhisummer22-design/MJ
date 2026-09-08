"""Tool Registry managing available controlled tools."""

from mj.tools.base import BaseTool
from mj.tools.gmail.gmail_tools import (
    GmailDraftTool,
    GmailInboxTool,
    GmailSearchTool,
    GmailSendTool,
    GmailSummarizeTool,
)
from mj.tools.system.brightness_control import (
    BrightnessControlTool,
    GetBrightnessTool,
    SetBrightnessTool,
)
from mj.tools.system.create_folder import CreateFolderTool
from mj.tools.system.file_operations import (
    CopyFileTool,
    DeleteFileTool,
    FileOperationsTool,
    MoveFileTool,
    RenameFileTool,
)
from mj.tools.system.open_app import OpenApplicationTool
from mj.tools.system.open_location import (
    OpenFileExplorerTool,
    OpenLocationTool,
    OpenSystemLocationTool,
)
from mj.tools.system.process_monitor import (
    GetProcessesTool,
    ListProcessesTool,
    ProcessMonitorTool,
)
from mj.tools.system.search_files import FindFilesTool, SearchFilesTool
from mj.tools.system.system_info import GetSystemInfoTool
from mj.tools.system.system_overview import (
    GetOverviewTool,
    GetResourceOverviewTool,
    SystemOverviewTool,
)
from mj.tools.system.volume_control import (
    GetVolumeTool,
    SetVolumeTool,
    VolumeControlTool,
)
from mj.tools.system.window_control import (
    ActiveWindowTool,
    CloseWindowTool,
    FindWindowTool,
    FocusWindowTool,
    ListWindowsTool,
    MaximizeWindowTool,
    MinimizeWindowTool,
    RestoreWindowTool,
    SnapWindowTool,
    WindowControlTool,
    WindowOperationsTool,
)


class ToolRegistry:
    """Registry maintaining instances and schemas for executable system tools."""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        """Register a tool instance."""
        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool | None:
        """Retrieve a registered tool by its full identifier name."""
        return self._tools.get(name)

    def has(self, name: str) -> bool:
        """Check if a tool name is registered."""
        return name in self._tools

    def list_tools(self) -> list[BaseTool]:
        """Return list of all registered tool instances."""
        return list(self._tools.values())


_default_registry: ToolRegistry | None = None


from mj.tools.web.browser_tool import (
    BrowserBackTool,
    BrowserClickTool,
    BrowserCloseTabTool,
    BrowserForwardTool,
    BrowserNavigateTool,
    BrowserOpenTool,
    BrowserScrollTool,
    BrowserSearchTool,
    BrowserSessionTool,
    BrowserTypeTool,
)
from mj.tools.web.search_tool import WebSearchTool


def get_default_tool_registry() -> ToolRegistry:
    """Return singleton ToolRegistry with standard Step 1.12 & Phase 2 tools registered."""
    global _default_registry
    if _default_registry is None:
        reg = ToolRegistry()
        reg.register(OpenApplicationTool())
        reg.register(OpenSystemLocationTool())
        reg.register(OpenFileExplorerTool())
        reg.register(OpenLocationTool())
        reg.register(CreateFolderTool())
        reg.register(SearchFilesTool())
        reg.register(FindFilesTool())
        reg.register(VolumeControlTool())
        reg.register(GetVolumeTool())
        reg.register(SetVolumeTool())
        reg.register(BrightnessControlTool())
        reg.register(GetBrightnessTool())
        reg.register(SetBrightnessTool())
        reg.register(ProcessMonitorTool())
        reg.register(ListProcessesTool())
        reg.register(GetProcessesTool())
        reg.register(SystemOverviewTool())
        reg.register(GetOverviewTool())
        reg.register(GetResourceOverviewTool())
        reg.register(GetSystemInfoTool())
        reg.register(WindowControlTool())
        reg.register(ListWindowsTool())
        reg.register(ActiveWindowTool())
        reg.register(FindWindowTool())
        reg.register(WindowOperationsTool())
        reg.register(FocusWindowTool())
        reg.register(MinimizeWindowTool())
        reg.register(MaximizeWindowTool())
        reg.register(RestoreWindowTool())
        reg.register(CloseWindowTool())
        reg.register(SnapWindowTool())
        # Controlled File Operations (Phase 2.12)
        reg.register(FileOperationsTool())
        reg.register(RenameFileTool())
        reg.register(CopyFileTool())
        reg.register(MoveFileTool())
        reg.register(DeleteFileTool())
        # Web Search & Browser Automation (P2-A & Phase 2.16 & Phase 2.17)
        reg.register(WebSearchTool())
        # Phase 2.17 Core Browser Tools (9 Authoritative Tools)
        reg.register(BrowserOpenTool())
        reg.register(BrowserNavigateTool())
        reg.register(BrowserSearchTool())
        reg.register(BrowserTypeTool())
        reg.register(BrowserClickTool())
        reg.register(BrowserScrollTool())
        reg.register(BrowserBackTool())
        reg.register(BrowserForwardTool())
        reg.register(BrowserCloseTabTool())
        # Phase 2.16 Browser Lifecycle Management
        reg.register(BrowserSessionTool())
        # Gmail (Phase 4). Registered unconditionally: whether Gmail is actually usable
        # depends on credentials and a connected account, and the tools report that
        # themselves with an actionable message. A tool that disappears when unconfigured
        # would instead have MJ claim it cannot read email at all.
        reg.register(GmailInboxTool())
        reg.register(GmailSearchTool())
        reg.register(GmailSummarizeTool())
        reg.register(GmailDraftTool())
        reg.register(GmailSendTool())
        _default_registry = reg
    return _default_registry



