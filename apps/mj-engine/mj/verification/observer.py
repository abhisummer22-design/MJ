"""Read-only SystemObserver capturing sanitized state observations."""

import ctypes
import os
import re
import uuid
from pathlib import Path
from typing import Any, Final

from mj.confirmation.models import sanitize_arguments
from mj.domain.tool import ToolResult
from mj.verification.models import Observation, ObservationSource

# Regex pattern for redacting sensitive tokens in string representations
SECRET_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(?:sk-[a-zA-Z0-9_-]{20,}|AIza[0-9A-Za-z-_]{35}|Bearer\s+[a-zA-Z0-9\._-]+|mj_live_[a-zA-Z0-9]{16,})\b"
)


def sanitize_evidence_payload(data: Any) -> Any:
    """Recursively redact secrets and credentials from observation evidence."""
    if isinstance(data, dict):
        return sanitize_arguments(data)
    if isinstance(data, list):
        return [sanitize_evidence_payload(item) for item in data]
    if isinstance(data, str):
        return SECRET_PATTERN.sub("[REDACTED_SECRET]", data)
    return data


class SystemObserver:
    """Strictly read-only observer that captures system state without introducing side-effects."""

    def observe_filesystem(
        self,
        path: Path | str,
        task_id: str | None = None,
        step_id: str | None = None,
        call_id: str | None = None,
    ) -> Observation:
        """Observe filesystem state for a given path in a strictly read-only manner."""
        p = Path(path)
        exists = p.exists()
        is_dir = p.is_dir() if exists else False
        is_file = p.is_file() if exists else False

        data = {
            "path": str(p),
            "exists": exists,
            "is_directory": is_dir,
            "is_file": is_file,
            "size_bytes": p.stat().st_size if exists and is_file else None,
        }

        return Observation(
            observation_id=f"obs_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            step_id=step_id,
            call_id=call_id,
            source=ObservationSource.FILESYSTEM,
            data=sanitize_evidence_payload(data),
            confidence=1.0,
        )

    def observe_process(
        self,
        pid: int | None,
        name_hint: str | None = None,
        task_id: str | None = None,
        step_id: str | None = None,
        call_id: str | None = None,
    ) -> Observation:
        """Check whether a process PID exists on the host machine without modifying process state."""
        exists = False
        if pid is not None and pid > 0:
            if os.name == "nt":
                # Windows read-only process query (PROCESS_QUERY_LIMITED_INFORMATION = 0x1000)
                try:
                    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                    handle = ctypes.windll.kernel32.OpenProcess(
                        PROCESS_QUERY_LIMITED_INFORMATION,
                        False,
                        pid,
                    )
                    if handle:
                        ctypes.windll.kernel32.CloseHandle(handle)
                        exists = True
                except Exception:  # noqa: BLE001
                    exists = False
            else:
                # Unix non-destructive signal 0 check
                try:
                    os.kill(pid, 0)
                    exists = True
                except OSError:
                    exists = False

        data = {
            "pid": pid,
            "name_hint": name_hint,
            "exists": exists,
        }

        return Observation(
            observation_id=f"obs_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            step_id=step_id,
            call_id=call_id,
            source=ObservationSource.PROCESS,
            data=sanitize_evidence_payload(data),
            confidence=1.0 if exists else 0.8,
        )

    def observe_tool_response(
        self,
        result: ToolResult,
        required_fields: list[str] | None = None,
        task_id: str | None = None,
        step_id: str | None = None,
        call_id: str | None = None,
    ) -> Observation:
        """Verify the integrity and schema of an in-memory tool execution payload."""
        data_payload = result.data if isinstance(result.data, dict) else {"raw": result.data}
        has_required = True
        missing_fields = []

        if required_fields:
            for field in required_fields:
                if field not in data_payload:
                    has_required = False
                    missing_fields.append(field)

        data = {
            "tool_name": result.tool_name,
            "success": result.success,
            "has_required_fields": has_required,
            "missing_fields": missing_fields,
            "payload_summary": sanitize_evidence_payload(data_payload),
        }

        return Observation(
            observation_id=f"obs_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            step_id=step_id,
            call_id=call_id or result.call_id,
            source=ObservationSource.TOOL_RESPONSE,
            data=data,
            confidence=1.0 if has_required else 0.0,
        )

    def observe_window(
        self,
        hwnd: int | None,
        task_id: str | None = None,
        step_id: str | None = None,
        call_id: str | None = None,
    ) -> Observation:
        """Check window state using hwnd."""
        exists = False
        is_foreground = False

        if hwnd is not None and hwnd > 0 and os.name == "nt":
            try:
                user32 = ctypes.windll.user32
                exists = bool(user32.IsWindow(hwnd))
                if exists:
                    fg_hwnd = user32.GetForegroundWindow()
                    is_foreground = (hwnd == fg_hwnd)
            except Exception:  # noqa: BLE001, S110
                pass

        data = {
            "hwnd": hwnd,
            "exists": exists,
            "is_foreground": is_foreground,
        }

        return Observation(
            observation_id=f"obs_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            step_id=step_id,
            call_id=call_id,
            source=ObservationSource.WINDOW,
            data=data,
            confidence=1.0 if exists else 0.0,
        )

    def observe_volume(
        self,
        task_id: str | None = None,
        step_id: str | None = None,
        call_id: str | None = None,
    ) -> Observation:
        """Check system volume."""
        data = {"supported": False}
        confidence = 0.0

        try:
            from mj.tools.system.audio.provider import WindowsCoreAudioProvider
            provider = WindowsCoreAudioProvider()
            state = provider._sync_execute_com()
            data = {
                "supported": True,
                "volume": state.volume,
                "muted": state.muted,
            }
            confidence = 1.0
        except Exception:  # noqa: BLE001, S110
            pass

        return Observation(
            observation_id=f"obs_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            step_id=step_id,
            call_id=call_id,
            source=ObservationSource.SYSTEM,
            data=data,
            confidence=confidence,
        )

    def observe_brightness(
        self,
        task_id: str | None = None,
        step_id: str | None = None,
        call_id: str | None = None,
    ) -> Observation:
        """Check system brightness."""
        data = {"supported": False}
        confidence = 0.0

        try:
            from mj.tools.system.display.provider import WindowsDisplayBrightnessProvider
            provider = WindowsDisplayBrightnessProvider()
            state = provider._sync_execute_dxva2()
            data = {
                "supported": state.supported,
                "brightness": state.brightness,
            }
            confidence = 1.0 if state.supported else 0.0
        except Exception:  # noqa: BLE001, S110
            pass

        return Observation(
            observation_id=f"obs_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            step_id=step_id,
            call_id=call_id,
            source=ObservationSource.SYSTEM,
            data=data,
            confidence=confidence,
        )

