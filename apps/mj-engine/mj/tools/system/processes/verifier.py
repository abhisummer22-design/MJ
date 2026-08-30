"""Lightweight post-observation verification for process monitoring results."""

import asyncio
from mj.core.logging import get_logger
from mj.tools.system.processes.models import ProcessInfo
from mj.tools.system.processes.provider import BaseProcessProvider

logger = get_logger("mj.tools.system.processes.verifier")


class ProcessResultVerifier:
    """Performs non-intrusive existence verification on selected process items."""

    def __init__(self, provider: BaseProcessProvider) -> None:
        self.provider = provider

    async def verify_results(
        self,
        results: list[ProcessInfo],
        timeout_seconds: float = 2.0,
    ) -> tuple[list[ProcessInfo], bool]:
        """Verify that returned processes are currently still observable.
        
        Returns updated results with per-record `verified` flag, and overall verified bool.
        """
        if not results:
            return [], True

        async def _check_item(proc: ProcessInfo) -> ProcessInfo:
            try:
                exists = await asyncio.wait_for(
                    self.provider.process_exists(proc.pid),
                    timeout=timeout_seconds,
                )
                proc_copy = proc.model_copy()
                proc_copy.verified = exists
                return proc_copy
            except Exception as err:
                logger.debug(f"Verification check failed for PID {proc.pid}: {err}")
                proc_copy = proc.model_copy()
                proc_copy.verified = False
                return proc_copy

        verified_results = await asyncio.gather(*[_check_item(p) for p in results])
        all_verified = all(p.verified for p in verified_results)
        return list(verified_results), all_verified
