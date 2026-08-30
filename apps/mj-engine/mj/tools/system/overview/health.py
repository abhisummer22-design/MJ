"""Deterministic health status classification and threshold evaluation (Phase 2.10)."""

from dataclasses import dataclass
from mj.tools.system.overview.models import HealthStatus


@dataclass(frozen=True)
class HealthThresholds:
    """Configurable threshold boundaries for system resource load classification."""

    cpu_critical: float = 90.0
    memory_critical: float = 90.0
    cpu_high: float = 75.0
    memory_high: float = 80.0
    cpu_moderate: float = 50.0
    memory_moderate: float = 60.0


class HealthClassifier:
    """Evaluates multi-resource metrics against deterministic policies to categorize host health."""

    def __init__(self, thresholds: HealthThresholds | None = None) -> None:
        self.thresholds = thresholds or HealthThresholds()

    def classify(self, cpu_percent: float, memory_percent: float) -> tuple[HealthStatus, list[str]]:
        """Determine health tier and descriptive factors based on observed CPU and RAM."""
        reasons: list[str] = []
        t = self.thresholds

        # Critical tier: either resource critically saturated
        if cpu_percent >= t.cpu_critical or memory_percent >= t.memory_critical:
            if cpu_percent >= t.cpu_critical:
                reasons.append(f"CPU critical load ({cpu_percent:.1f}% >= {t.cpu_critical}%)")
            if memory_percent >= t.memory_critical:
                reasons.append(f"RAM critical load ({memory_percent:.1f}% >= {t.memory_critical}%)")
            return HealthStatus.CRITICAL_LOAD, reasons

        # High tier: either resource highly loaded
        if cpu_percent >= t.cpu_high or memory_percent >= t.memory_high:
            if cpu_percent >= t.cpu_high:
                reasons.append(f"CPU elevated load ({cpu_percent:.1f}% >= {t.cpu_high}%)")
            if memory_percent >= t.memory_high:
                reasons.append(f"RAM elevated load ({memory_percent:.1f}% >= {t.memory_high}%)")
            return HealthStatus.HIGH_LOAD, reasons

        # Moderate tier: either resource under moderate load
        if cpu_percent >= t.cpu_moderate or memory_percent >= t.memory_moderate:
            if cpu_percent >= t.cpu_moderate:
                reasons.append(f"CPU moderate load ({cpu_percent:.1f}% >= {t.cpu_moderate}%)")
            if memory_percent >= t.memory_moderate:
                reasons.append(f"RAM moderate load ({memory_percent:.1f}% >= {t.memory_moderate}%)")
            return HealthStatus.MODERATE_LOAD, reasons

        # Healthy tier: all resources within nominal thresholds
        reasons.append(f"CPU nominal ({cpu_percent:.1f}% < {t.cpu_moderate}%)")
        reasons.append(f"RAM nominal ({memory_percent:.1f}% < {t.memory_moderate}%)")
        return HealthStatus.HEALTHY, reasons


def format_uptime(uptime_seconds: float | None) -> str | None:
    """Convert uptime in seconds to friendly human string (e.g. '2d 5h 14m')."""
    if uptime_seconds is None or uptime_seconds < 0:
        return None

    total_sec = int(uptime_seconds)
    days, rem = divmod(total_sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)

    parts: list[str] = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0 or days > 0:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")

    return " ".join(parts)
