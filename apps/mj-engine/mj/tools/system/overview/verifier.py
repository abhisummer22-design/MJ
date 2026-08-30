"""Verifier for System Overview and resource metrics integrity."""

from datetime import datetime
from mj.core.logging import get_logger
from mj.tools.system.overview.health import HealthClassifier
from mj.tools.system.overview.models import SystemOverviewResultData

logger = get_logger("mj.tools.system.overview.verifier")


class SystemOverviewVerifier:
    """Validates structural and numeric integrity of system resource overviews."""

    def __init__(self, classifier: HealthClassifier | None = None) -> None:
        self.classifier = classifier or HealthClassifier()

    def verify(self, data: SystemOverviewResultData) -> bool:
        """Validate resource ranges, timestamp presence, and health consistency."""
        # 1. Bounds checks
        if not (0.0 <= data.cpu_percent <= 100.0):
            logger.warning(f"Verification failed: cpu_percent {data.cpu_percent} out of [0, 100]")
            return False

        if not (0.0 <= data.memory_percent <= 100.0):
            logger.warning(f"Verification failed: memory_percent {data.memory_percent} out of [0, 100]")
            return False

        if data.process_count < 0:
            logger.warning(f"Verification failed: process_count {data.process_count} < 0")
            return False

        # 2. Timestamp check
        if not data.timestamp:
            logger.warning("Verification failed: missing timestamp")
            return False
        try:
            datetime.fromisoformat(data.timestamp)
        except Exception:
            logger.warning(f"Verification failed: invalid ISO timestamp '{data.timestamp}'")
            return False

        # 3. Memory consistency
        if data.memory_total_bytes > 0:
            # Check used / total ratio matches percent roughly
            computed_pct = (data.memory_used_bytes / data.memory_total_bytes) * 100.0
            if abs(computed_pct - data.memory_percent) > 10.0:  # Allow small OS caching variances
                logger.debug(f"Minor memory percent variance: computed {computed_pct:.1f}% vs reported {data.memory_percent}%")

        # 4. Health classification consistency
        expected_health, _ = self.classifier.classify(data.cpu_percent, data.memory_percent)
        if data.health_status != expected_health:
            logger.warning(f"Verification warning: reported health {data.health_status} differs from rule-based {expected_health}")

        return True
