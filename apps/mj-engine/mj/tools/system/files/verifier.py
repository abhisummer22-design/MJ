"""State verifier verifying filesystem post-conditions for controlled file operations."""

import asyncio
from pathlib import Path

from mj.tools.system.files.errors import FileOperationVerificationFailedError
from mj.tools.system.files.models import FileOperationType
from mj.tools.system.files.provider import BaseFileOperationProvider


class FileOperationVerifier:
    """Verifies that filesystem mutations converge to the expected target state."""

    def __init__(self, provider: BaseFileOperationProvider | None = None) -> None:
        self.provider = provider

    async def verify_operation(
        self,
        operation: FileOperationType | str,
        source: Path,
        destination: Path | None = None,
        retries: int = 3,
        poll_interval: float = 0.05,
    ) -> tuple[bool, str]:
        """Verify the post-condition of a file operation.

        Returns:
            Tuple of (is_verified, evidence_string).

        Raises:
            FileOperationVerificationFailedError: If state does not match expected post-condition.
        """
        op_str = operation.value if isinstance(operation, FileOperationType) else str(operation).lower()

        for attempt in range(retries):
            if self.provider:
                src_obs = await self.provider.observe(source)
                src_exists = src_obs.get("exists", False)
                dst_exists = False
                if destination:
                    dst_obs = await self.provider.observe(destination)
                    dst_exists = dst_obs.get("exists", False)
            else:
                src_exists = source.exists()
                dst_exists = destination.exists() if destination else False

            # Check post-condition by operation type
            if op_str == FileOperationType.RENAME.value:
                if not src_exists and dst_exists:
                    return True, f"Rename verified: '{source.name}' removed, '{destination.name}' present on disk."

            elif op_str == FileOperationType.COPY.value:
                if src_exists and dst_exists:
                    return True, f"Copy verified: Source '{source.name}' retained, destination '{destination}' present on disk."

            elif op_str == FileOperationType.MOVE.value:
                if not src_exists and dst_exists:
                    return True, f"Move verified: Source '{source.name}' absent, destination '{destination}' present on disk."

            elif op_str == FileOperationType.DELETE.value and not src_exists:
                return True, f"Delete verified: Target '{source}' is confirmed absent from filesystem."


            if attempt < retries - 1:
                await asyncio.sleep(poll_interval)

        # Verification failed after all retries
        if op_str == FileOperationType.RENAME.value:
            details = f"Source exists={src_exists}, Destination exists={dst_exists} (expected Source=False, Dest=True)"
        elif op_str == FileOperationType.COPY.value:
            details = f"Source exists={src_exists}, Destination exists={dst_exists} (expected Source=True, Dest=True)"
        elif op_str == FileOperationType.MOVE.value:
            details = f"Source exists={src_exists}, Destination exists={dst_exists} (expected Source=False, Dest=True)"
        elif op_str == FileOperationType.DELETE.value:
            details = f"Target exists={src_exists} (expected Target=False)"
        else:
            details = f"Unknown operation '{op_str}'"

        raise FileOperationVerificationFailedError(op_str, details)
