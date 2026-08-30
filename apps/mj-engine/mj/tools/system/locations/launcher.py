"""Location launcher orchestrating resolution, validation, adapter execution, and verification."""

import logging
import time

from mj.domain.enums import VerificationStatus
from mj.execution.models import ExecutionContext
from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.adapters.windows import WindowsAdapter
from mj.tools.system.locations.errors import (
    DriveNotFoundError,
    FileExplorerOpenFailedError,
    FileExplorerTimeoutError,
    InvalidLocationError,
    KnownFolderUnavailableError,
    LocationError,
    LocationNotFoundError,
    LocationVerificationFailedError,
)
from mj.tools.system.locations.models import (
    LocationLaunchResultData,
    LocationRecord,
    LocationResolutionResult,
)
from mj.tools.system.locations.resolver import LocationResolver
from mj.tools.system.locations.validator import LocationTargetValidator
from mj.tools.system.locations.verifier import LocationLaunchVerifier
from mj.tools.system.models import SystemToolResult

logger = logging.getLogger("mj.tools.system.locations.launcher")


class LocationLauncher:
    """Coordinates resolution, validation, adapter invocation, and observation for system locations."""

    def __init__(
        self,
        adapter: BaseSystemAdapter | None = None,
        resolver: LocationResolver | None = None,
        validator: LocationTargetValidator | None = None,
        verifier: LocationLaunchVerifier | None = None,
        max_retries: int = 1,
    ) -> None:
        self.adapter = adapter or WindowsAdapter()
        self.resolver = resolver or LocationResolver()
        self.validator = validator or LocationTargetValidator()
        self.verifier = verifier or LocationLaunchVerifier()
        self.max_retries = max(0, max_retries)

    async def open_location(
        self,
        target: str,
        context: ExecutionContext | None = None,
        dry_run: bool = False,
    ) -> SystemToolResult:
        """Resolve, validate, open, and verify a File Explorer system location."""
        # 1. Resolve target query or alias
        res: LocationResolutionResult = self.resolver.resolve(target)
        if not res.resolved or res.record is None:
            err_code = res.error_code or "LOCATION_NOT_FOUND"
            msg = res.message or f"Could not resolve location '{target}'."

            if err_code == "DRIVE_NOT_FOUND":
                raise DriveNotFoundError(target)
            elif err_code == "KNOWN_FOLDER_UNAVAILABLE":
                raise KnownFolderUnavailableError(target)
            elif err_code == "INVALID_LOCATION":
                raise InvalidLocationError(target, msg)
            raise LocationNotFoundError(target, msg)

        record: LocationRecord = res.record

        # 2. Validate safety and path existence
        sanitized_target_path = self.validator.validate(record)

        # 3. Dry run simulation
        if dry_run:
            payload = LocationLaunchResultData(
                target_type=record.target_type.value,
                target=record.name,
                display_name=record.display_name,
                resolved_path=record.resolved_path,
                pid=9999,
                status="COMPLETED",
                started=True,
            )
            return SystemToolResult(
                success=True,
                status="COMPLETED",
                data=payload.model_dump(),
                verification_status=VerificationStatus.VERIFIED.value,
            )

        # 4. Execute with bounded retry
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                launch_time = time.time()
                adapter_res = await self.adapter.open_location(
                    target_path=sanitized_target_path,
                    arguments={"target_type": record.target_type.value, "name": record.name},
                )

                if not adapter_res.success:
                    raise FileExplorerOpenFailedError(
                        target=record.display_name,
                        reason=adapter_res.error.get("message") if adapter_res.error else "Adapter returned failure",
                    )

                pid = adapter_res.data.get("pid") if adapter_res.data else None

                # 5. Verify location opened
                v_res = await self.verifier.verify_location_opened(
                    record=record,
                    pid=pid,
                    launch_timestamp=launch_time,
                )

                if v_res.verified and v_res.status == VerificationStatus.VERIFIED:
                    payload = LocationLaunchResultData(
                        target_type=record.target_type.value,
                        target=record.name,
                        display_name=record.display_name,
                        resolved_path=record.resolved_path,
                        pid=pid,
                        status="COMPLETED",
                        started=True,
                    )
                    return SystemToolResult(
                        success=True,
                        status="COMPLETED",
                        data=payload.model_dump(),
                        verification_status=v_res.status.value,
                    )
                else:
                    raise LocationVerificationFailedError(
                        target=record.display_name,
                        reason=v_res.evidence,
                    )

            except Exception as err:  # noqa: BLE001
                last_error = err
                logger.warning("Attempt %d to open '%s' failed: %s", attempt + 1, record.display_name, err)
                if attempt < self.max_retries:
                    continue

        if last_error:
            if isinstance(
                last_error,
                (
                    FileExplorerOpenFailedError,
                    LocationVerificationFailedError,
                    FileExplorerTimeoutError,
                    LocationError,
                ),
            ):
                raise last_error
            raise FileExplorerOpenFailedError(
                target=record.display_name,
                reason=str(last_error),
            ) from last_error

        raise FileExplorerOpenFailedError(
            target=record.display_name,
            reason="Unknown error encountered during File Explorer launch.",
        )
