"""ApplicationLauncher orchestrating discovery, resolution, validation, launch, and verification."""

import time

from mj.core.logging import get_logger
from mj.execution.models import ExecutionContext
from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.adapters.windows import WindowsAdapter
from mj.tools.system.applications.discovery import ApplicationDiscoveryService
from mj.tools.system.applications.errors import (
    ApplicationAmbiguousError,
    ApplicationLaunchFailedError,
    ApplicationLaunchTimeoutError,
    ApplicationNotFoundError,
    ApplicationVerificationFailedError,
)
from mj.tools.system.applications.models import (
    LaunchResultData,
)
from mj.tools.system.applications.resolver import ApplicationResolver
from mj.tools.system.applications.validator import LaunchTargetValidator
from mj.tools.system.applications.verifier import ApplicationLaunchVerifier
from mj.tools.system.models import SystemToolResult

logger = get_logger("mj.tools.system.applications.launcher")


class ApplicationLauncher:
    """End-to-end coordinator for controlled Windows application discovery and execution."""

    def __init__(
        self,
        adapter: BaseSystemAdapter | None = None,
        discovery_service: ApplicationDiscoveryService | None = None,
        resolver: ApplicationResolver | None = None,
        validator: LaunchTargetValidator | None = None,
        verifier: ApplicationLaunchVerifier | None = None,
        max_retries: int = 1,
    ) -> None:
        self.discovery_service = discovery_service or ApplicationDiscoveryService()
        self.resolver = resolver or ApplicationResolver(discovery_service=self.discovery_service)
        self.validator = validator or LaunchTargetValidator()
        self.verifier = verifier or ApplicationLaunchVerifier()
        self.adapter = adapter or WindowsAdapter()
        self.max_retries = max_retries

    async def launch(
        self,
        query: str | None = None,
        application_id: str | None = None,
        context: ExecutionContext | None = None,
        dry_run: bool = False,
    ) -> SystemToolResult:
        """Resolve, validate, execute, and verify application launch."""
        start_time = time.time()
        logger.info("Resolving application for query='%s', app_id='%s'", query, application_id)

        # 1. Target Resolution
        resolution = self.resolver.resolve(query=query, application_id=application_id)
        if not resolution.resolved or not resolution.record:
            if resolution.is_ambiguous:
                candidates_names = [c.record.display_name for c in resolution.candidates]
                raise ApplicationAmbiguousError(
                    query=query or "",
                    candidate_names=candidates_names,
                )
            if resolution.error_code == "APPLICATION_TARGET_INVALID":
                from mj.tools.system.applications.errors import ApplicationTargetInvalidError

                raise ApplicationTargetInvalidError(resolution.message or "Invalid application target query.")

            raise ApplicationNotFoundError(query=query or application_id or "")

        record = resolution.record
        logger.info("Resolved application '%s' (%s)", record.display_name, record.executable_path)

        # 2. Target Validation
        validated_path = self.validator.validate(record)

        if dry_run:
            return SystemToolResult(
                success=True,
                status="COMPLETED",
                data={
                    "dry_run": True,
                    "application_id": record.application_id,
                    "display_name": record.display_name,
                    "executable_name": record.executable_name,
                    "executable_path": str(validated_path),
                    "resolved_executable": record.executable_name,
                    "status": "ready_to_launch",
                },
                verification_status="NOT_REQUIRED",
            )

        # 3. Controlled Launch with Bounded Retry
        last_error: Exception | None = None
        for attempt in range(1 + self.max_retries):
            try:
                launch_time = time.time()
                adapter_res = await self.adapter.launch_application(
                    application_name=record.display_name,
                    arguments={"executable_path": str(validated_path), "record": record.model_dump()},
                )

                pid = None
                if adapter_res.data and "pid" in adapter_res.data:
                    pid = adapter_res.data["pid"]

                # 4. Observation & Verification
                v_res = await self.verifier.verify_launch(
                    record=record,
                    pid=pid,
                    launch_timestamp=launch_time,
                )

                if v_res.verified:
                    duration = time.time() - start_time
                    logger.info(
                        "Application '%s' successfully launched and verified in %.2fs (PID=%s)",
                        record.display_name,
                        duration,
                        pid,
                    )
                    payload = LaunchResultData(
                        application_id=record.application_id,
                        display_name=record.display_name,
                        executable_name=record.executable_name,
                        executable_path=str(validated_path),
                        pid=pid,
                        status="COMPLETED",
                    )
                    return SystemToolResult(
                        success=True,
                        status="COMPLETED",
                        data=payload.model_dump(),
                        verification_status=v_res.status.value,
                    )
                else:
                    raise ApplicationVerificationFailedError(
                        app_name=record.display_name,
                        reason=v_res.evidence,
                    )

            except Exception as err:  # noqa: BLE001
                last_error = err
                logger.warning("Attempt %d to launch '%s' failed: %s", attempt + 1, record.display_name, err)
                if attempt < self.max_retries:
                    continue

        if last_error:
            if isinstance(
                last_error,
                (ApplicationLaunchFailedError, ApplicationVerificationFailedError, ApplicationLaunchTimeoutError),
            ):
                raise last_error
            raise ApplicationLaunchFailedError(
                f"Failed to launch '{record.display_name}': {last_error}"
            ) from last_error

        raise ApplicationLaunchFailedError(f"Launch failed for '{record.display_name}'")
