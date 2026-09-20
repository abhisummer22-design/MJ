"""Verification registry managing tool-to-strategy dispatching."""

from mj.verification.strategies import (
    BaseVerificationStrategy,
    BrightnessVerificationStrategy,
    FileOperationVerificationStrategy,
    FileSearchVerificationStrategy,
    FilesystemVerificationStrategy,
    NoVerificationStrategy,
    ProcessMonitorVerificationStrategy,
    ProcessVerificationStrategy,
    ScreenshotVerificationStrategy,
    StructureValidationStrategy,
    SystemOverviewVerificationStrategy,
    VolumeVerificationStrategy,
    WebSearchVerificationStrategy,
    WindowVerificationStrategy,
)


class VerificationRegistry:
    """Registry maintaining verification strategy providers."""

    def __init__(self) -> None:
        self._strategies: list[BaseVerificationStrategy] = []
        self._fallback: BaseVerificationStrategy = NoVerificationStrategy()

    def register(self, strategy: BaseVerificationStrategy) -> None:
        """Register a verification strategy (prepended for priority)."""
        self._strategies.insert(0, strategy)

    def get_strategy_for_tool(self, tool_name: str) -> BaseVerificationStrategy:
        """Find the most appropriate verification strategy for a tool name."""
        for strategy in self._strategies:
            if strategy.supports(tool_name):
                return strategy
        return self._fallback

    def list_strategies(self) -> list[BaseVerificationStrategy]:
        """Return all registered verification strategies."""
        return list(self._strategies)


_default_verification_registry: VerificationRegistry | None = None


def get_default_verification_registry() -> VerificationRegistry:
    """Return singleton VerificationRegistry pre-populated with standard strategies."""
    global _default_verification_registry
    if _default_verification_registry is None:
        reg = VerificationRegistry()
        reg.register(WebSearchVerificationStrategy())
        reg.register(ScreenshotVerificationStrategy())
        reg.register(FileOperationVerificationStrategy())
        reg.register(WindowVerificationStrategy())
        reg.register(SystemOverviewVerificationStrategy())
        reg.register(ProcessMonitorVerificationStrategy())
        reg.register(BrightnessVerificationStrategy())
        reg.register(VolumeVerificationStrategy())
        reg.register(FileSearchVerificationStrategy())
        reg.register(FilesystemVerificationStrategy())
        reg.register(ProcessVerificationStrategy())
        reg.register(StructureValidationStrategy())
        _default_verification_registry = reg
    return _default_verification_registry



