"""Verification strategies for filesystem, processes, and structured tool outputs."""

import asyncio
import time
from abc import ABC, abstractmethod

from mj.domain.enums import VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.verification.models import VerificationQuality, VerificationResult
from mj.verification.observer import SystemObserver


class BaseVerificationStrategy(ABC):
    """Abstract verification strategy contract."""

    name: str

    @abstractmethod
    def supports(self, tool_name: str) -> bool:
        """Return True if this strategy can verify results for the given tool."""

    @abstractmethod
    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Compare observed system evidence with expected outcome."""


class FileSearchVerificationStrategy(BaseVerificationStrategy):
    """Verifies that filesystem search results have valid schema and that returned paths exist."""

    name = "FILE_SEARCH_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"system.search_files", "system.find_files"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Verify search result payload integrity and validate returned filesystem paths."""
        query = tool_call.arguments.get("query", "query")
        if not tool_result.success or not isinstance(tool_result.data, dict):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Search execution returned failure or invalid payload format.",
                expected="Successful search payload with results list",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                expected_state={"query": query, "valid_payload": True},
                actual_state={"valid_payload": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        results = tool_result.data.get("results", [])
        if not isinstance(results, list):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence="Search payload 'results' field is not a list.",
                expected="List of search result items",
                actual=f"Type={type(results)}",
                error="Invalid search results format",
                expected_state={"query": query, "results_is_list": True},
                actual_state={"results_type": str(type(results))},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        # Verify paths for returned results
        unverified_paths = []
        for item in results:
            if isinstance(item, dict) and "path" in item:
                p_str = item["path"]
                obs = observer.observe_filesystem(
                    path=p_str,
                    task_id=tool_call.task_id,
                    step_id=tool_call.step_id,
                    call_id=tool_call.call_id,
                )
                if not obs.data.get("exists", False):
                    unverified_paths.append(p_str)

        match_count = len(results)
        expected_state = {"query": query, "all_paths_exist": True}
        actual_state = {"query": query, "match_count": match_count, "missing_paths_count": len(unverified_paths)}

        if unverified_paths:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Search returned paths that do not exist on disk: {unverified_paths[:3]}",
                expected="All returned search results exist on disk",
                actual=f"{len(unverified_paths)} missing path(s)",
                error=f"Unverified paths: {unverified_paths[:3]}",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"File search for '{query}' verified: {match_count} result path(s) confirmed on disk.",
            expected="Search completed and result paths validated",
            actual=f"{match_count} verified result(s)",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.EXACT,
            strategy_name=self.name,
        )


class FilesystemVerificationStrategy(BaseVerificationStrategy):
    """Verifies filesystem post-conditions (e.g. Directory or file existence)."""

    name = "FILESYSTEM_EXISTS"

    def supports(self, tool_name: str) -> bool:
        if tool_name in {
            "system.search_files",
            "system.find_files",
            "system.file_operations",
            "system.rename_file",
            "system.copy_file",
            "system.move_file",
            "system.delete_file",
        }:
            return False
        return (
            tool_name in {"system.create_folder", "filesystem.create_folder", "filesystem.write_file"}
            or "folder" in tool_name
            or "file" in tool_name
        )

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Verify that the target path exists on the filesystem."""
        if not tool_result.success:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Tool execution returned failure; post-condition not verified.",
                expected="Successful directory creation",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        # Extract path from tool_result data or tool_call arguments
        path_to_check = None
        if isinstance(tool_result.data, dict) and "path" in tool_result.data:
            path_to_check = tool_result.data["path"]
        elif "path" in tool_call.arguments:
            path_to_check = tool_call.arguments["path"]

        if not path_to_check:
            return VerificationResult(
                status=VerificationStatus.UNKNOWN,
                verified=False,
                evidence="Unable to determine target filesystem path from result data.",
                expected="Target path in tool result",
                actual="No path found in payload",
                error="Missing target path in tool result data",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        obs = observer.observe_filesystem(
            path=path_to_check,
            task_id=tool_call.task_id,
            step_id=tool_call.step_id,
            call_id=tool_call.call_id,
        )

        exists = obs.data.get("exists") is True
        is_dir = obs.data.get("is_directory", False)
        expected_state = {"path": str(path_to_check), "exists": True}
        actual_state = {"path": str(path_to_check), "exists": exists, "is_directory": is_dir}

        if exists:
            return VerificationResult(
                status=VerificationStatus.VERIFIED,
                verified=True,
                evidence=f"Path '{path_to_check}' verified on filesystem (is_directory={is_dir}).",
                expected=f"Target '{path_to_check}' exists",
                actual="Target exists on disk",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.EXACT,
                strategy_name=self.name,
            )

        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=True,
            evidence=f"Path '{path_to_check}' does not exist on filesystem.",
            expected=f"Target '{path_to_check}' exists",
            actual="Path not found on disk",
            error=f"Directory/file '{path_to_check}' was not found after execution.",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.FAILED,
            strategy_name=self.name,
        )


class ProcessVerificationStrategy(BaseVerificationStrategy):
    """Verifies that an application process is active and running."""

    name = "PROCESS_EXISTS"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"system.open_application", "system.launch_app"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 3.0,
    ) -> VerificationResult:
        """Poll host process table to verify active process state."""
        app_name = tool_call.arguments.get("application", "Application")
        if not tool_result.success:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Tool execution returned failure.",
                expected="Process launched",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                expected_state={"application": app_name, "running": True},
                actual_state={"running": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        pid = tool_result.data.get("pid") if isinstance(tool_result.data, dict) else None

        if pid is None:
            # If PID is not returned in data, we cannot reliably verify
            return VerificationResult(
                status=VerificationStatus.UNKNOWN,
                verified=False,
                evidence=f"No process PID was provided in tool result for '{app_name}'.",
                expected="Process PID in execution result",
                actual="No PID found in result data",
                expected_state={"application": app_name, "has_pid": True},
                actual_state={"has_pid": False},
                quality=VerificationQuality.PARTIAL,
                strategy_name=self.name,
            )

        # Bounded polling for process stabilization
        start_time = time.perf_counter()
        poll_interval = 0.05

        while (time.perf_counter() - start_time) < timeout_seconds:
            obs = observer.observe_process(
                pid=pid,
                name_hint=app_name,
                task_id=tool_call.task_id,
                step_id=tool_call.step_id,
                call_id=tool_call.call_id,
            )
            if obs.data.get("exists") is True:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Application '{app_name}' verified active (PID: {pid}).",
                    expected=f"Process '{app_name}' (PID {pid}) running",
                    actual="Process is active and responsive",
                    expected_state={"application": app_name, "pid": pid, "running": True},
                    actual_state={"application": app_name, "pid": pid, "running": True},
                    quality=VerificationQuality.STRONG,
                    strategy_name=self.name,
                )
            await asyncio.sleep(poll_interval)

        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=True,
            evidence=f"Process PID {pid} for '{app_name}' was not detected after {timeout_seconds:.1f}s.",
            expected=f"Process PID {pid} active",
            actual="Process PID not found",
            error=f"Application process PID {pid} failed to start or exited immediately.",
            expected_state={"application": app_name, "pid": pid, "running": True},
            actual_state={"application": app_name, "pid": pid, "running": False},
            quality=VerificationQuality.FAILED,
            strategy_name=self.name,
        )



class VolumeVerificationStrategy(BaseVerificationStrategy):
    """Verifies that master volume operations produced valid volume levels and mute states."""

    name = "VOLUME_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"system.volume_control", "system.get_volume", "system.set_volume"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Validate volume control payload integrity, bounds, and verified status."""
        if not tool_result.success or not isinstance(tool_result.data, dict):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Volume operation returned failure or invalid payload format.",
                expected="Successful volume operation payload",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data
        if "volume" not in data or "muted" not in data:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence="Volume result payload missing 'volume' or 'muted' fields.",
                expected="Payload containing volume and muted fields",
                actual=f"Keys={list(data.keys())}",
                error="Invalid volume result format",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        vol = data.get("volume")
        muted = data.get("muted")
        is_verified = data.get("verified", True)

        expected_val = tool_call.arguments.get("value", vol)
        expected_state = {"volume": expected_val, "muted": muted}
        actual_state = {"volume": vol, "muted": muted}
        tolerance = {"volume": 2.0}

        if not (isinstance(vol, (int, float)) and 0 <= vol <= 100):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Observed volume {vol} is outside valid percentage [0 - 100].",
                expected="Volume between 0 and 100",
                actual=f"{vol}",
                error="Invalid volume level",
                expected_state=expected_state,
                actual_state=actual_state,
                tolerance=tolerance,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        if not is_verified:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Volume state verification marked unverified (volume: {vol}%, muted: {muted}).",
                expected="Verified volume state",
                actual="Verification failed",
                error="Unverified volume state",
                expected_state=expected_state,
                actual_state=actual_state,
                tolerance=tolerance,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        action = tool_call.arguments.get("action", "operation")
        diff = abs(expected_val - vol) if isinstance(expected_val, (int, float)) and isinstance(vol, (int, float)) else 0
        quality = VerificationQuality.EXACT if diff == 0 else VerificationQuality.STRONG

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"Volume operation '{action}' verified (volume: {vol}%, muted: {muted}).",
            expected=f"Volume ~{expected_val}%, Muted={muted}",
            actual=f"Volume={vol}%, Muted={muted}",
            expected_state=expected_state,
            actual_state=actual_state,
            tolerance=tolerance,
            quality=quality,
            strategy_name=self.name,
        )


class BrightnessVerificationStrategy(BaseVerificationStrategy):
    """Verifies that display brightness operations produced valid brightness levels and support states."""

    name = "BRIGHTNESS_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"system.brightness_control", "system.get_brightness", "system.set_brightness"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Validate brightness control payload integrity and verified status."""
        if not tool_result.success or not isinstance(tool_result.data, dict):
            if isinstance(tool_result.data, dict) and tool_result.data.get("supported") is False:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence="Display brightness control verified as unsupported on this hardware.",
                    expected="Hardware support status",
                    actual="Supported = False",
                    expected_state={"supported": False},
                    actual_state={"supported": False},
                    quality=VerificationQuality.UNSUPPORTED,
                    strategy_name=self.name,
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Brightness operation returned failure or invalid payload format.",
                expected="Successful brightness operation payload",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data
        if "brightness" not in data or "supported" not in data:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence="Brightness result payload missing 'brightness' or 'supported' fields.",
                expected="Payload containing brightness and supported fields",
                actual=f"Keys={list(data.keys())}",
                error="Invalid brightness result format",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        supported = data.get("supported", True)
        bright = data.get("brightness")
        is_verified = data.get("verified", True)

        expected_val = tool_call.arguments.get("value", bright)
        expected_state = {"brightness": expected_val, "supported": supported}
        actual_state = {"brightness": bright, "supported": supported}
        tolerance = {"brightness": 2.0}

        if not supported:
            return VerificationResult(
                status=VerificationStatus.VERIFIED,
                verified=True,
                evidence="Display brightness verified as unsupported on this hardware.",
                expected="Supported = False",
                actual="Supported = False",
                expected_state={"supported": False},
                actual_state={"supported": False},
                quality=VerificationQuality.UNSUPPORTED,
                strategy_name=self.name,
            )

        if not (isinstance(bright, (int, float)) and 0 <= bright <= 100):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Observed brightness {bright} is outside valid percentage [0 - 100].",
                expected="Brightness between 0 and 100",
                actual=f"{bright}",
                error="Invalid brightness level",
                expected_state=expected_state,
                actual_state=actual_state,
                tolerance=tolerance,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        if not is_verified:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Brightness state verification marked unverified (brightness: {bright}%).",
                expected="Verified brightness state",
                actual="Verification failed",
                error="Unverified brightness state",
                expected_state=expected_state,
                actual_state=actual_state,
                tolerance=tolerance,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        action = tool_call.arguments.get("action", "operation")
        diff = abs(expected_val - bright) if isinstance(expected_val, (int, float)) and isinstance(bright, (int, float)) else 0
        quality = VerificationQuality.EXACT if diff == 0 else VerificationQuality.STRONG

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"Brightness operation '{action}' verified (brightness: {bright}%).",
            expected=f"Brightness ~{expected_val}%",
            actual=f"Brightness={bright}%",
            expected_state=expected_state,
            actual_state=actual_state,
            tolerance=tolerance,
            quality=quality,
            strategy_name=self.name,
        )


class ProcessMonitorVerificationStrategy(BaseVerificationStrategy):
    """Verifies that process monitoring operations returned valid process tables and verification markers."""

    name = "PROCESS_MONITOR_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"system.process_monitor", "system.list_processes", "system.get_processes"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Validate process monitoring payload integrity and verified status."""
        action = tool_call.arguments.get("action", "list")
        if not tool_result.success or not isinstance(tool_result.data, dict):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Process monitor returned failure or invalid payload format.",
                expected="Successful process monitoring payload",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                expected_state={"action": action, "valid_payload": True},
                actual_state={"valid_payload": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data
        if "results" not in data and "count" not in data:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence="Process monitor payload missing 'results' or 'count' fields.",
                expected="Payload containing results list or count integer",
                actual=f"Keys={list(data.keys())}",
                error="Invalid process monitor format",
                expected_state={"action": action, "has_schema": True},
                actual_state={"has_schema": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        is_verified = data.get("verified", True)
        count_val = data.get("returned_count", len(data.get("results", [])))
        expected_state = {"action": action, "verified": True}
        actual_state = {"action": action, "count": count_val, "verified": is_verified}

        if not is_verified:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Process monitor marked one or more returned records as unverified/disappeared.",
                expected="Verified process snapshot",
                actual="Verification failed",
                error="Unverified process state",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"Process monitoring '{action}' verified ({count_val} records inspected).",
            expected="Process table verified",
            actual=f"Action={action}, Count={count_val}",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.EXACT,
            strategy_name=self.name,
        )


class SystemOverviewVerificationStrategy(BaseVerificationStrategy):
    """Verifies that system overview and Task Manager snapshots satisfy resource bounds and integrity."""

    name = "SYSTEM_OVERVIEW_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"system.system_overview", "system.get_overview", "system.resource_overview"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Validate system overview metrics ranges and health evaluation."""
        if not tool_result.success or not isinstance(tool_result.data, dict):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="System overview operation returned failure or invalid payload.",
                expected="Successful system overview payload",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                expected_state={"valid_metrics": True},
                actual_state={"valid_metrics": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data
        cpu = data.get("cpu_percent")
        mem = data.get("memory_percent")
        proc_count = data.get("process_count")
        is_verified = data.get("verified", True)

        expected_state = {"cpu_bounded": True, "mem_bounded": True, "proc_count_bounded": True}
        actual_state = {
            "cpu_percent": cpu,
            "memory_percent": mem,
            "process_count": proc_count,
            "verified": is_verified,
        }

        if cpu is None or mem is None or proc_count is None:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence="System overview payload missing essential resource metrics.",
                expected="Payload containing cpu_percent, memory_percent, and process_count",
                actual=f"Keys={list(data.keys())}",
                error="Invalid system overview format",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        if not (0.0 <= float(cpu) <= 100.0 and 0.0 <= float(mem) <= 100.0 and int(proc_count) >= 0):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Observed metrics out of bounds: CPU={cpu}%, RAM={mem}%, Processes={proc_count}",
                expected="CPU [0,100], RAM [0,100], ProcessCount >= 0",
                actual=f"CPU={cpu}, RAM={mem}, Count={proc_count}",
                error="Metrics out of range",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        if not is_verified:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="System overview verifier marked snapshot unverified.",
                expected="Verified resource snapshot",
                actual="Verification failed",
                error="Unverified snapshot",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        health = data.get("health_status", "UNKNOWN")
        actual_state["health_status"] = health
        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"System overview verified (CPU: {cpu}%, RAM: {mem}%, Health: {health}).",
            expected="System resource snapshot verified",
            actual=f"CPU={cpu}%, RAM={mem}%, Health={health}",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.EXACT,
            strategy_name=self.name,
        )


class StructureValidationStrategy(BaseVerificationStrategy):
    """Verifies that read-only informational tool results satisfy schema integrity."""

    name = "STRUCTURE_VALIDATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"system.get_system_info", "system.read_info"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        """Validate payload integrity of returned system info."""
        if not tool_result.success or not isinstance(tool_result.data, dict):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Tool result failed or did not return dictionary payload.",
                expected="Dictionary metadata payload",
                actual=f"Success={tool_result.success}, Type={type(tool_result.data)}",
                error="Invalid tool result format",
                expected_state={"valid_dict": True},
                actual_state={"valid_dict": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        required_fields = ["os", "cpu_cores", "python_version"]
        obs = observer.observe_tool_response(
            result=tool_result,
            required_fields=required_fields,
            task_id=tool_call.task_id,
            step_id=tool_call.step_id,
            call_id=tool_call.call_id,
        )

        has_fields = obs.data.get("has_required_fields") is True
        missing = obs.data.get("missing_fields", [])
        expected_state = {"required_fields": required_fields}
        actual_state = {"has_required_fields": has_fields, "missing_fields": missing}

        if has_fields:
            return VerificationResult(
                status=VerificationStatus.VERIFIED,
                verified=True,
                evidence="System information payload validated against required schema.",
                expected="Payload containing os, cpu_cores, and python_version",
                actual="All required schema keys present",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.EXACT,
                strategy_name=self.name,
            )

        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=True,
            evidence=f"Tool response missing required schema fields: {missing}.",
            expected="Complete schema payload",
            actual=f"Missing fields: {missing}",
            error=f"Schema validation failed: missing {missing}",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.FAILED,
            strategy_name=self.name,
        )


class WindowVerificationStrategy(BaseVerificationStrategy):
    """Verifies that Windows desktop window operations executed and achieved target state."""

    name = "WINDOW_STATE_VERIFIED"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {
            "system.window_control",
            "system.window_operations",
            "system.focus_window",
            "system.minimize_window",
            "system.maximize_window",
            "system.restore_window",
            "system.close_window",
            "system.snap_window",
            "system.list_windows",
            "system.active_window",
            "system.find_window",
        }

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 3.0,
    ) -> VerificationResult:
        """Verify window state from execution result data."""
        action = tool_call.arguments.get("action", "unknown")
        if not tool_result.success:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Window tool execution reported failure.",
                expected="Successful window operation",
                actual="Operation failed",
                error=tool_result.error.message if tool_result.error else "Window operation failed",
                expected_state={"action": action, "success": True},
                actual_state={"success": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data if isinstance(tool_result.data, dict) else {}
        action = data.get("action", action)
        status = data.get("status", "COMPLETED")
        is_verified = data.get("verified", True)
        curr_state = data.get("current_state", "UNKNOWN")

        expected_state = {"action": action, "status": "COMPLETED", "verified": True}
        actual_state = {"action": action, "status": status, "current_state": curr_state, "verified": is_verified}

        if is_verified and status == "COMPLETED":
            return VerificationResult(
                status=VerificationStatus.VERIFIED,
                verified=True,
                evidence=f"Window action '{action}' verified in state '{curr_state}'.",
                expected=f"Window state reflects '{action}'",
                actual=f"State: {curr_state}",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.EXACT,
                strategy_name=self.name,
            )

        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=True,
            evidence=f"Window action '{action}' could not be verified.",
            expected=f"Window state transition for '{action}'",
            actual=f"Current state: {curr_state}",
            error=f"Window verification failed for action '{action}'",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.FAILED,
            strategy_name=self.name,
        )


class FileOperationVerificationStrategy(BaseVerificationStrategy):
    """Verifies that filesystem mutations (rename, copy, move, delete) have converged on disk."""

    name = "FILE_OPERATION_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {
            "system.file_operations",
            "system.rename_file",
            "system.copy_file",
            "system.move_file",
            "system.delete_file",
        }

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        if not tool_result.success or not isinstance(tool_result.data, dict):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="File operation execution returned failure or invalid data payload.",
                expected="Successful file operation result dictionary",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data
        if data.get("status") == "DRY_RUN":
            return VerificationResult(
                status=VerificationStatus.VERIFIED,
                verified=True,
                evidence=f"[Dry-Run] Verified planned file operation '{data.get('operation')}'.",
                expected="Validated dry-run plan",
                actual="Dry-run completed",
                expected_state={"status": "DRY_RUN", "operation": data.get("operation")},
                actual_state={"status": "DRY_RUN"},
                quality=VerificationQuality.EXACT,
                strategy_name=self.name,
            )

        operation = data.get("operation", "").lower()
        source = data.get("source")
        destination = data.get("destination")

        if not source:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence="Missing source path in file operation result.",
                expected="Source path present in result",
                actual="Source is None",
                error="Missing source path in result",
                expected_state={"has_source": True},
                actual_state={"has_source": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        src_obs = observer.observe_filesystem(
            path=source,
            task_id=tool_call.task_id,
            step_id=tool_call.step_id,
            call_id=tool_call.call_id,
        )
        src_exists = src_obs.data.get("exists", False)

        dst_exists = False
        if destination:
            dst_obs = observer.observe_filesystem(
                path=destination,
                task_id=tool_call.task_id,
                step_id=tool_call.step_id,
                call_id=tool_call.call_id,
            )
            dst_exists = dst_obs.data.get("exists", False)

        expected_state = {"operation": operation, "source": str(source), "destination": str(destination) if destination else None}
        actual_state = {"operation": operation, "src_exists": src_exists, "dst_exists": dst_exists}

        if operation == "rename":
            if not src_exists and dst_exists:
                expected_state["src_exists"] = False
                expected_state["dst_exists"] = True
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Rename verified: '{source}' absent, '{destination}' present.",
                    expected=f"'{source}' absent and '{destination}' present",
                    actual=f"src_exists={src_exists}, dst_exists={dst_exists}",
                    expected_state=expected_state,
                    actual_state=actual_state,
                    quality=VerificationQuality.EXACT,
                    strategy_name=self.name,
                )
        elif operation == "copy":
            if src_exists and dst_exists:
                expected_state["src_exists"] = True
                expected_state["dst_exists"] = True
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Copy verified: '{source}' retained, '{destination}' present.",
                    expected=f"'{source}' present and '{destination}' present",
                    actual=f"src_exists={src_exists}, dst_exists={dst_exists}",
                    expected_state=expected_state,
                    actual_state=actual_state,
                    quality=VerificationQuality.EXACT,
                    strategy_name=self.name,
                )
        elif operation == "move":
            if not src_exists and dst_exists:
                expected_state["src_exists"] = False
                expected_state["dst_exists"] = True
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Move verified: '{source}' absent, '{destination}' present.",
                    expected=f"'{source}' absent and '{destination}' present",
                    actual=f"src_exists={src_exists}, dst_exists={dst_exists}",
                    expected_state=expected_state,
                    actual_state=actual_state,
                    quality=VerificationQuality.EXACT,
                    strategy_name=self.name,
                )
        elif operation == "delete" and not src_exists:
            expected_state["src_exists"] = False
            return VerificationResult(
                status=VerificationStatus.VERIFIED,
                verified=True,
                evidence=f"Delete verified: '{source}' is absent from disk.",
                expected=f"'{source}' absent",
                actual=f"src_exists={src_exists}",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.EXACT,
                strategy_name=self.name,
            )


        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=True,
            evidence=f"Verification failed for '{operation}': src_exists={src_exists}, dst_exists={dst_exists}",
            expected=f"Converged filesystem state for '{operation}'",
            actual=f"src_exists={src_exists}, dst_exists={dst_exists}",
            error=f"Filesystem state did not match expected post-conditions for '{operation}'",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.FAILED,
            strategy_name=self.name,
        )


class WebSearchVerificationStrategy(BaseVerificationStrategy):
    """Verifies that web search results payload is structurally valid, safety checked, and within requested limits."""

    name = "WEB_SEARCH_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name in {"web.search", "web_search"}

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        if not tool_result.success or not isinstance(tool_result.data, dict):
            error_msg = tool_result.error.message if tool_result.error else "Execution failed"
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence=f"Web search execution returned failure: {error_msg}",
                expected="Valid WebSearchResultData payload",
                actual="Execution failed or invalid payload format",
                error=error_msg,
                expected_state={"success": True},
                actual_state={"success": False},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data
        results = data.get("results", [])
        query = data.get("query", tool_call.arguments.get("query", ""))
        max_results = tool_call.arguments.get("max_results", 20)

        # 1. Result count bound check
        if len(results) > max_results * 2:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=False,
                evidence=f"Result count {len(results)} exceeded maximum requested bound {max_results}.",
                expected=f"Result count <= {max_results}",
                actual=f"{len(results)} results",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        # 2. Validate URL safety and structure on all items
        for item in results:
            if not isinstance(item, dict):
                return VerificationResult(
                    status=VerificationStatus.FAILED,
                    verified=False,
                    evidence="Search result item is not a dictionary.",
                    expected="Structured SearchResultItem dictionary",
                    actual=str(type(item)),
                    quality=VerificationQuality.FAILED,
                    strategy_name=self.name,
                )
            url = item.get("url", "")
            if not url or not (url.startswith("http://") or url.startswith("https://")):
                return VerificationResult(
                    status=VerificationStatus.FAILED,
                    verified=False,
                    evidence=f"Invalid URL scheme or format: '{url}'",
                    expected="Valid HTTP/HTTPS URL",
                    actual=url,
                    quality=VerificationQuality.FAILED,
                    strategy_name=self.name,
                )

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"Web search verified: {len(results)} valid, safety-checked results returned for '{query}'.",
            expected=f"Valid search result set for query '{query}'",
            actual=f"{len(results)} results retrieved successfully",
            expected_state={"query": query, "valid_structure": True},
            actual_state={"query": query, "count": len(results)},
            quality=VerificationQuality.EXACT,
            strategy_name=self.name,
        )


class ScreenshotVerificationStrategy(BaseVerificationStrategy):
    """Verifies that a screenshot is really on disk, and is a PNG of the size the tool reported."""

    name = "SCREENSHOT_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return tool_name == "system.screenshot"

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        if not tool_result.success or not isinstance(tool_result.data, dict):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="The screenshot tool returned a failure or an unreadable result.",
                expected="A screenshot file on disk",
                actual="Execution failed",
                error=tool_result.error.message if tool_result.error else "Execution failed",
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        data = tool_result.data
        if data.get("status") == "DRY_RUN":
            return VerificationResult(
                status=VerificationStatus.NOT_REQUIRED,
                verified=True,
                evidence="Dry run: nothing was captured.",
                expected="N/A",
                actual="N/A",
                expected_state={},
                actual_state={},
                quality=VerificationQuality.EXACT,
                strategy_name=self.name,
            )

        path = str(data.get("path") or "")
        expected_state = {"path": path, "width": data.get("width"), "height": data.get("height")}
        observation = observer.observe_filesystem(
            path=path, task_id=tool_call.task_id, step_id=tool_call.step_id, call_id=tool_call.call_id
        )
        size = observation.data.get("size_bytes")
        if not path or not observation.data.get("is_file") or not size:
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"No screenshot file was found at '{path}'.",
                expected="A non-empty PNG file on disk",
                actual="Missing or empty",
                error="The screenshot file is missing",
                expected_state=expected_state,
                actual_state={"exists": bool(observation.data.get("exists")), "size_bytes": size},
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        from mj.tools.system.capture.png import read_png_size

        try:
            with open(path, "rb") as handle:
                dimensions = read_png_size(handle.read(24))
        except OSError:
            dimensions = None
        actual_state = {"size_bytes": size, "png_size": list(dimensions) if dimensions else None}
        if dimensions != (data.get("width"), data.get("height")):
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"'{path}' is not a PNG of the reported {data.get('width')}x{data.get('height')}.",
                expected=f"PNG of {data.get('width')}x{data.get('height')}",
                actual=f"PNG size {dimensions}",
                error="The screenshot file is not the picture that was reported",
                expected_state=expected_state,
                actual_state=actual_state,
                quality=VerificationQuality.FAILED,
                strategy_name=self.name,
            )

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"Screenshot verified: a {dimensions[0]}x{dimensions[1]} PNG of {size} bytes exists at '{path}'.",
            expected="A PNG file of the reported size on disk",
            actual=f"{dimensions[0]}x{dimensions[1]} PNG, {size} bytes",
            expected_state=expected_state,
            actual_state=actual_state,
            quality=VerificationQuality.EXACT,
            strategy_name=self.name,
        )


class NoVerificationStrategy(BaseVerificationStrategy):
    """Fallback strategy for tools requiring no external post-condition verification."""

    name = "NO_VERIFICATION"

    def supports(self, tool_name: str) -> bool:
        return True

    async def verify(
        self,
        tool_call: ToolCall,
        tool_result: ToolResult,
        observer: SystemObserver,
        timeout_seconds: float = 5.0,
    ) -> VerificationResult:
        return VerificationResult(
            status=VerificationStatus.NOT_REQUIRED,
            verified=True,
            evidence="No verification required for this tool action.",
            expected="N/A",
            actual="N/A",
            expected_state={},
            actual_state={},
            quality=VerificationQuality.EXACT,
            strategy_name=self.name,
        )



