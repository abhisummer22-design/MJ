"""Risk assessment, side-effect classification, and tool risk metadata registry."""

import re
from typing import Any, Final

from mj.decision.models import RouteDecision, RouteType
from mj.domain.enums import RiskLevel
from mj.security.models import SideEffectType, ToolPolicy

# High-risk action keyword indicators
HIGH_RISK_KEYWORDS_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:delete|erase|format|kill|terminate|shutdown|reboot|restart|send\s+email|send\s+mail|rmdir|unlink|rm\s+-rf)\b",
    re.IGNORECASE,
)

MEDIUM_RISK_KEYWORDS_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:create|make|move|rename|modify|close|quit|set\s+volume|set\s+brightness)\b",
    re.IGNORECASE,
)

# Standard tool security registry
DEFAULT_TOOL_POLICIES: Final[dict[str, ToolPolicy]] = {
    # Low-risk tools
    "system.open_application": ToolPolicy(
        tool_name="system.open_application",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        confirmation_required=False,
        description="Launch an application on Windows desktop",
        policy_id="sys_app_open_policy",
    ),
    "system.open_system_location": ToolPolicy(
        tool_name="system.open_system_location",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        confirmation_required=False,
        description="Open Windows File Explorer, This PC, local drives, or system directories",
        policy_id="sys_open_location_policy",
    ),
    "system.open_file_explorer": ToolPolicy(
        tool_name="system.open_file_explorer",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        confirmation_required=False,
        description="Open Windows File Explorer",
        policy_id="sys_open_file_explorer_policy",
    ),
    "system.open_location": ToolPolicy(
        tool_name="system.open_location",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        confirmation_required=False,
        description="Open local Windows directory or drive location",
        policy_id="sys_open_loc_policy",
    ),
    "system.create_folder": ToolPolicy(
        tool_name="system.create_folder",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Create folder on local disk",
        policy_id="sys_create_folder_policy",
    ),
    "system.clear_chat": ToolPolicy(
        tool_name="system.clear_chat",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Clear conversation messages and history for the active session",
        policy_id="sys_clear_chat_policy",
    ),

    "system.search_files": ToolPolicy(
        tool_name="system.search_files",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Search for files and folders on local disk",
        policy_id="sys_search_files_policy",
    ),
    "system.find_files": ToolPolicy(
        tool_name="system.find_files",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Search for files and folders on local disk (alias)",
        policy_id="sys_find_files_policy",
    ),
    "system.get_system_info": ToolPolicy(
        tool_name="system.get_system_info",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Get operating system and hardware info",
        policy_id="sys_get_info_policy",
    ),
    "system.read_info": ToolPolicy(
        tool_name="system.read_info",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Read local system status, CPU, memory, or battery",
        policy_id="sys_read_info_policy",
    ),
    "system.process_monitor": ToolPolicy(
        tool_name="system.process_monitor",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Inspect, search, rank, and count running Windows processes",
        policy_id="sys_process_monitor_policy",
    ),
    "system.list_processes": ToolPolicy(
        tool_name="system.list_processes",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="List active processes on Windows host",
        policy_id="sys_list_procs_policy",
    ),
    "system.get_processes": ToolPolicy(
        tool_name="system.get_processes",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="List active processes",
        policy_id="sys_proc_list_policy",
    ),
    "system.system_overview": ToolPolicy(
        tool_name="system.system_overview",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Retrieve host system health, CPU, RAM, and Task Manager overview",
        policy_id="sys_overview_policy",
    ),
    "system.get_overview": ToolPolicy(
        tool_name="system.get_overview",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Get system health and resource summary",
        policy_id="sys_get_overview_policy",
    ),
    "system.resource_overview": ToolPolicy(
        tool_name="system.resource_overview",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Inspect system resource utilization and active process summary",
        policy_id="sys_res_overview_policy",
    ),
    "web.search": ToolPolicy(
        tool_name="web.search",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Execute live search on the web",
        policy_id="web_search_policy",
    ),
    "web_search": ToolPolicy(
        tool_name="web_search",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Execute live search on the web (alias)",
        policy_id="web_search_alias_policy",
    ),
    "browser.open": ToolPolicy(
        tool_name="browser.open",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Start or reuse a browser session, optionally loading an initial webpage",
        policy_id="browser_open_policy",
    ),
    "browser.navigate": ToolPolicy(
        tool_name="browser.navigate",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Navigate active browser page to a specified URL",
        policy_id="browser_nav_policy",
    ),
    "browser.search": ToolPolicy(
        tool_name="browser.search",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Perform search query directly inside the browser UI",
        policy_id="browser_search_policy",
    ),
    "browser.type": ToolPolicy(
        tool_name="browser.type",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Type text into an input field or text area on active webpage",
        policy_id="browser_type_policy",
    ),
    "browser.click": ToolPolicy(
        tool_name="browser.click",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Click element, button, or link on active webpage",
        policy_id="browser_click_policy",
    ),
    "browser.scroll": ToolPolicy(
        tool_name="browser.scroll",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Scroll active webpage vertically",
        policy_id="browser_scroll_policy",
    ),
    "browser.back": ToolPolicy(
        tool_name="browser.back",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Navigate back in browser history",
        policy_id="browser_back_policy",
    ),
    "browser.forward": ToolPolicy(
        tool_name="browser.forward",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Navigate forward in browser history",
        policy_id="browser_fwd_policy",
    ),
    "browser.close_tab": ToolPolicy(
        tool_name="browser.close_tab",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Close specific tab or active tab in browser session",
        policy_id="browser_close_tab_policy",
    ),
    "browser.session": ToolPolicy(
        tool_name="browser.session",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Manage browser session lifecycles, contexts, tabs, and health",
        policy_id="browser_session_policy",
    ),
    "browser.open_url": ToolPolicy(
        tool_name="browser.open_url",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Open URL in browser (compatibility alias)",
        policy_id="browser_open_url_alias_policy",
    ),
    "browser.read_page": ToolPolicy(
        tool_name="browser.read_page",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Read web page content (compatibility alias)",
        policy_id="browser_read_policy",
    ),
    "browser.screenshot": ToolPolicy(
        tool_name="browser.screenshot",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Capture screenshot of active webpage (compatibility alias)",
        policy_id="browser_screenshot_policy",
    ),
    "browser.fill": ToolPolicy(
        tool_name="browser.fill",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Fill text into input field or form on webpage (compatibility alias)",
        policy_id="browser_fill_policy",
    ),
    "browser.close": ToolPolicy(
        tool_name="browser.close",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Close active browser session (compatibility alias)",
        policy_id="browser_close_policy",
    ),
    "memory.read": ToolPolicy(
        tool_name="memory.read",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Retrieve stored user preferences or facts",
        policy_id="memory_read_policy",
    ),
    "system.window_control": ToolPolicy(
        tool_name="system.window_control",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Controlled Windows window management: list, active, find, focus, minimize, maximize, restore, close, move, resize, or snap desktop windows",
        policy_id="sys_window_control_policy",
    ),
    "system.list_windows": ToolPolicy(
        tool_name="system.list_windows",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="List active visible desktop windows",
        policy_id="sys_list_windows_policy",
    ),
    "system.active_window": ToolPolicy(
        tool_name="system.active_window",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Get active foreground desktop window",
        policy_id="sys_active_window_policy",
    ),
    "system.find_window": ToolPolicy(
        tool_name="system.find_window",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Find desktop window by title or process",
        policy_id="sys_find_window_policy",
    ),
    "system.window_operations": ToolPolicy(
        tool_name="system.window_operations",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Inspect, focus, minimize, maximize, restore, move, resize, snap, or close desktop windows",
        policy_id="sys_window_ops_policy",
    ),
    "system.focus_window": ToolPolicy(
        tool_name="system.focus_window",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Bring target window to foreground",
        policy_id="sys_focus_win_policy",
    ),
    "system.minimize_window": ToolPolicy(
        tool_name="system.minimize_window",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Minimize target window to taskbar",
        policy_id="sys_minimize_win_policy",
    ),
    "system.maximize_window": ToolPolicy(
        tool_name="system.maximize_window",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Maximize target window to fill desktop display",
        policy_id="sys_maximize_win_policy",
    ),
    "system.restore_window": ToolPolicy(
        tool_name="system.restore_window",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Restore target window geometry",
        policy_id="sys_restore_win_policy",
    ),
    "system.snap_window": ToolPolicy(
        tool_name="system.snap_window",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Snap target window to monitor zone",
        policy_id="sys_snap_win_policy",
    ),
    "system.close_window": ToolPolicy(
        tool_name="system.close_window",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Gracefully close target application window",
        policy_id="sys_close_win_policy",
    ),
    # Controlled File Operations (Phase 2.12)
    "system.file_operations": ToolPolicy(

        tool_name="system.file_operations",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Controlled local file and directory operations: rename, copy, move, and delete",
        policy_id="sys_file_ops_policy",
    ),
    "system.rename_file": ToolPolicy(
        tool_name="system.rename_file",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Rename a local file or directory",
        policy_id="sys_rename_file_policy",
    ),
    "system.copy_file": ToolPolicy(
        tool_name="system.copy_file",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Copy a file or directory to a target location",
        policy_id="sys_copy_file_policy",
    ),
    "system.move_file": ToolPolicy(
        tool_name="system.move_file",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Move a file or directory to a target location",
        policy_id="sys_move_file_policy",
    ),
    "system.delete_file": ToolPolicy(
        tool_name="system.delete_file",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Safely delete a file or empty directory (Confirmation Required)",
        policy_id="sys_delete_file_policy",
    ),
    "system.file_overwrite": ToolPolicy(
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Overwrite existing destination file (Confirmation Required)",
        policy_id="sys_file_overwrite_policy",
    ),
    # Medium-risk tools
    "filesystem.create_folder": ToolPolicy(

        tool_name="filesystem.create_folder",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Create directory on local filesystem",
        policy_id="fs_create_dir_policy",
    ),
    "filesystem.move_file": ToolPolicy(
        tool_name="filesystem.move_file",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Move or rename file",
        policy_id="fs_move_policy",
    ),
    "filesystem.rename_file": ToolPolicy(
        tool_name="filesystem.rename_file",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Rename file",
        policy_id="fs_rename_policy",
    ),
    "system.volume_control": ToolPolicy(
        tool_name="system.volume_control",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Control Windows master audio volume level and mute state",
        policy_id="sys_vol_control_policy",
    ),
    "system.get_volume": ToolPolicy(
        tool_name="system.get_volume",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Get Windows master audio volume level and mute state",
        policy_id="sys_get_vol_policy",
    ),
    "system.set_volume": ToolPolicy(
        tool_name="system.set_volume",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Change audio output volume",
        policy_id="sys_vol_policy",
    ),
    "system.brightness_control": ToolPolicy(
        tool_name="system.brightness_control",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Control Windows display brightness percentage",
        policy_id="sys_bright_control_policy",
    ),
    "system.get_brightness": ToolPolicy(
        tool_name="system.get_brightness",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.READ_ONLY,
        confirmation_required=False,
        description="Get Windows display brightness percentage and support status",
        policy_id="sys_get_bright_policy",
    ),
    "system.set_brightness": ToolPolicy(
        tool_name="system.set_brightness",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Change screen brightness",
        policy_id="sys_bright_policy",
    ),
    "system.power_control": ToolPolicy(
        tool_name="system.power_control",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Lock the screen or cancel a pending shutdown",
        policy_id="sys_power_control_policy",
    ),
    "system.radio_control": ToolPolicy(
        tool_name="system.radio_control",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Turn Wi-Fi or Bluetooth on, or check whether it is on",
        policy_id="sys_radio_control_policy",
    ),
    "system.screenshot": ToolPolicy(
        tool_name="system.screenshot",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Save a screenshot of the screen as a PNG file",
        policy_id="sys_screenshot_policy",
    ),
    "system.close_app": ToolPolicy(
        tool_name="system.close_app",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Gracefully close an application window",
        policy_id="sys_close_app_policy",
    ),
    # High-risk tools
    "filesystem.delete_file": ToolPolicy(
        tool_name="filesystem.delete_file",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Permanently delete a file",
        policy_id="fs_delete_file_policy",
    ),
    "filesystem.delete_folder": ToolPolicy(
        tool_name="filesystem.delete_folder",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Permanently delete a folder and all its contents",
        policy_id="fs_delete_folder_policy",
    ),
    "system.kill_process": ToolPolicy(
        tool_name="system.kill_process",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Forcefully kill a running process",
        policy_id="sys_kill_proc_policy",
    ),
    "gmail.send": ToolPolicy(
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.EXTERNAL_COMMUNICATION,
        confirmation_required=True,
        description="Send an email to external recipients",
        policy_id="gmail_send_policy",
    ),
    "system.reboot": ToolPolicy(
        tool_name="system.reboot",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Restart or shut down host computer",
        policy_id="sys_reboot_policy",
    ),
    "system.modify_credentials": ToolPolicy(
        tool_name="system.modify_credentials",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Modify stored credentials or passwords",
        policy_id="sys_cred_policy",
    ),
    "system.change_security": ToolPolicy(
        tool_name="system.change_security",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Modify firewall or system security settings",
        policy_id="sys_sec_policy",
    ),
}


ESCALATED_POLICIES: Final[dict[str, ToolPolicy]] = {
    "power_suspend": ToolPolicy(
        tool_name="system.power_control",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=False,
        description="Put the PC to sleep or hibernate it",
        policy_id="sys_power_suspend_policy",
    ),
    "power_off": ToolPolicy(
        tool_name="system.power_control",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Shut down, restart or sign out of the PC (Confirmation Required)",
        policy_id="sys_power_off_policy",
    ),
    "radio_off": ToolPolicy(
        tool_name="system.radio_control",
        risk_level=RiskLevel.MEDIUM,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Turn Wi-Fi or Bluetooth off (Confirmation Required)",
        policy_id="sys_radio_off_policy",
    ),
    # A copy, a move and a rename of one named file stay unprompted, because that is ordinary work.
    #
    # What is rated here is the source being a folder or a whole location, where the operation
    # reaches every file under it - and for `move` and `rename` that is as hard to undo as a delete,
    # since where the tree came from is the only record of it. HIGH rather than MEDIUM for the same
    # reason `power_off` is: the rating is about what the call will do to the disk, and the spelling
    # that reads least harmfully (`copy`) is spelled differently, not safer. So a user running
    # `deny_destructive_actions` refuses this too, which is what naming it HIGH is for.
    "file_bulk_source": ToolPolicy(
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description=(
            "Copy, move or rename a whole folder or location rather than one named file "
            "(Confirmation Required)"
        ),
        policy_id="sys_file_bulk_source_policy",
    ),
}
"""Policies a tool moves to when what it is asked to do is more serious than the tool's usual work."""

_DESTRUCTIVE_INTENT_WORDS = (
    "delete",
    "del",
    "remove",
    "erase",
    "hatao",
    "hata do",
    "mitao",
    "mita do",
    "khatam",
)
"""Free-text intent words, matched as substrings of the user's own words.

Deliberately not the whole alias set: substring-matching `rm` would fire on "confirm", "information"
and "warm" and demand confirmation for harmless requests. The exact check below is what guarantees
no destructive spelling is missed; this is only a backstop for a call whose `operation` is absent or
misspelled, so it is allowed to be approximate.

The spaced forms are here because Hinglish splits the imperative - someone asking to remove a file
says "hata do", not "hatao", and matching only the joined spelling misses the phrasing this project
actually hears.
"""


def assess_tool_risk(
    tool_name: str | None,
    route_decision: RouteDecision | None = None,
    text_or_target: str = "",
    arguments: dict[str, Any] | None = None,
) -> tuple[RiskLevel, SideEffectType, ToolPolicy | None]:
    """Determine operational risk and side-effect tier from tool name and route decision.

    `arguments` are the call's own arguments. The general file tool is one tool for four operations, so
    what it will do is in `operation`, not in its name and not necessarily in the words of the target.
    """
    # 1. Direct Tool Policy Lookup
    if tool_name and tool_name in DEFAULT_TOOL_POLICIES:
        policy = DEFAULT_TOOL_POLICIES[tool_name]
        # Dynamic risk escalation: file delete action and file overwrite action are HIGH risk
        if tool_name in ("system.file_operations", "system.rename_file", "system.copy_file", "system.move_file"):
            from mj.tools.system.files.models import is_destructive_operation

            t_lower = text_or_target.lower()
            goal_lower = route_decision.goal.lower() if route_decision else ""
            # Both shapes, because both are real: `operation` reaches here as the raw string a model or a
            # request sent, or as the enum member anything that validated it first left behind. Reading only
            # `str(...)` matched the first and silently skipped the second - `str(FileOperationType.DELETE)`
            # is `'FileOperationType.DELETE'` on 3.12, so a validated delete was assessed as a plain copy and
            # allowed. Deriving the answer from the tool's own alias map is what keeps that from returning.
            if is_destructive_operation((arguments or {}).get("operation")) or any(
                w in t_lower or w in goal_lower for w in _DESTRUCTIVE_INTENT_WORDS
            ):
                del_policy = DEFAULT_TOOL_POLICIES["system.delete_file"]
                return del_policy.risk_level, del_policy.side_effect, del_policy
            if any(w in t_lower or w in goal_lower for w in ("overwrite", "force", "replace", "over write")):
                over_policy = DEFAULT_TOOL_POLICIES["system.file_overwrite"]
                return over_policy.risk_level, over_policy.side_effect, over_policy

            # And a copy, move or rename whose source is a folder or a whole location rather than one
            # named file. Asked after the two above, not instead of them: a delete and an overwrite
            # decide for themselves, and this one is only ever about how much of the disk the source
            # stands for. `mj.tools.system.files.breadth` says how that is judged and why.
            from mj.tools.system.files.breadth import file_source_is_bulk

            if file_source_is_bulk(arguments):
                bulk_policy = ESCALATED_POLICIES["file_bulk_source"]
                return bulk_policy.risk_level, bulk_policy.side_effect, bulk_policy

        # One power tool and one radio tool cover both harmless and disruptive actions, so the action decides.
        # Both checks lean towards asking: an action they do not recognise counts as the disruptive one.
        if tool_name == "system.power_control":
            from mj.tools.system.power.models import power_confirmation_tier

            tier = power_confirmation_tier(arguments)
            if tier != "none":
                escalated = ESCALATED_POLICIES["power_off" if tier == "confirm" else "power_suspend"]
                return escalated.risk_level, escalated.side_effect, escalated
        if tool_name == "system.radio_control":
            from mj.tools.system.radios.models import radio_needs_confirmation

            if radio_needs_confirmation(arguments):
                escalated = ESCALATED_POLICIES["radio_off"]
                return escalated.risk_level, escalated.side_effect, escalated

        return policy.risk_level, policy.side_effect, policy



    # 2. Unknown Tool: default to HIGH risk & UNKNOWN side effect (never auto-allow!)
    if tool_name and tool_name not in DEFAULT_TOOL_POLICIES:
        return RiskLevel.HIGH, SideEffectType.UNKNOWN, None

    # 3. Route-based Risk Assessment
    if route_decision:
        if route_decision.route_type == RouteType.SAFE_REFUSAL:
            return RiskLevel.HIGH, SideEffectType.IRREVERSIBLE_SIDE_EFFECT, None
        if route_decision.route_type == RouteType.GMAIL_ACTION:
            return RiskLevel.HIGH, SideEffectType.EXTERNAL_COMMUNICATION, DEFAULT_TOOL_POLICIES.get("gmail.send")
        if route_decision.risk_level == RiskLevel.HIGH:
            return RiskLevel.HIGH, SideEffectType.IRREVERSIBLE_SIDE_EFFECT, None
        if route_decision.risk_level == RiskLevel.MEDIUM:
            return RiskLevel.MEDIUM, SideEffectType.REVERSIBLE_SIDE_EFFECT, None
        return RiskLevel.LOW, SideEffectType.READ_ONLY, None

    # 4. Text heuristic fallback
    if HIGH_RISK_KEYWORDS_RE.search(text_or_target):
        return RiskLevel.HIGH, SideEffectType.IRREVERSIBLE_SIDE_EFFECT, None
    if MEDIUM_RISK_KEYWORDS_RE.search(text_or_target):
        return RiskLevel.MEDIUM, SideEffectType.REVERSIBLE_SIDE_EFFECT, None

    return RiskLevel.LOW, SideEffectType.NO_SIDE_EFFECT, None
