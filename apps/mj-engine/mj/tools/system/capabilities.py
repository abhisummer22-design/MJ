import sys

from mj.tools.system.models import CapabilityState, SystemCapability


def _email_capability() -> SystemCapability:
    """Describe the Gmail capability as it stands right now (Phase 4).

    Three states, and MJ must not confuse them: no OAuth credentials at all (the user has
    to create them in Google Cloud), credentials but no connected account (one click in
    Settings), and connected (it works). The reason string is what the model repeats back
    to the user, so it names the actual next step rather than "email is unavailable".
    """
    try:
        from mj.core.config import get_settings
        from mj.gmail.token_store import get_token_store

        settings = get_settings()
        configured = bool(
            (getattr(settings, "GMAIL_CLIENT_ID", None) or "").strip()
            and (getattr(settings, "GMAIL_CLIENT_SECRET", None) or "").strip()
        )
        connected = configured and get_token_store().is_connected()
    except Exception:
        # Capability reporting must never be the thing that breaks a reply, so an
        # unreadable token file or half-built settings degrades to "not available".
        configured, connected = False, False

    if connected:
        reason = None
    elif configured:
        reason = "Gmail credentials are set up but no account is connected yet - connect one in Settings"
    else:
        reason = "Gmail needs a Google OAuth client ID and secret, added in Settings"

    return SystemCapability(
        name="email",
        available=connected,
        state=CapabilityState.AVAILABLE if connected else CapabilityState.UNAVAILABLE,
        description="Gmail: reading, searching, summarizing, drafting, and confirmed sending",
        reason=reason,
    )


class CapabilityRegistry:
    """Registry maintaining granular availability and implementation states of system capabilities."""

    def __init__(self) -> None:
        self._capabilities: dict[str, SystemCapability] = {}
        self._initialize_default_capabilities()

    def _initialize_default_capabilities(self) -> None:
        """Seed registry with Phase 2 capability roadmap."""
        default_items = [
            SystemCapability(
                name="applications",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Application discovery and controlled launch",
                reason=None,
            ),
            SystemCapability(
                name="filesystem",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="File explorer, This PC, and system directory navigation",
                reason=None,
            ),
            SystemCapability(
                name="file_search",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Fast local filesystem search and indexing",
                reason=None,
            ),
            SystemCapability(
                name="audio",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="System audio and output volume control",
                reason=None,
            ),
            SystemCapability(
                name="display",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Display brightness and screen control",
                reason=None,
            ),
            SystemCapability(
                name="processes",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Process monitoring and resource inspection",
                reason=None,
            ),
            SystemCapability(
                name="task_manager",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Task manager inspection and system resource overview",
                reason=None,
            ),
            SystemCapability(
                name="windows",
                available=sys.platform == "win32",
                state=CapabilityState.AVAILABLE if sys.platform == "win32" else CapabilityState.UNAVAILABLE,
                description="Window state, focus, minimization, maximization, restoration, snapping, and layout control",
                reason=None if sys.platform == "win32" else "Windows window management is supported only on Windows OS",
            ),
            SystemCapability(
                name="web_search",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Live web search, query research, and documentation discovery",
                reason=None,
            ),
            SystemCapability(
                name="browser",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Controlled web browser automation, page navigation, text extraction, form interaction, and screenshots",
                reason=None,
            ),
            SystemCapability(
                name="file_operations",
                available=True,
                state=CapabilityState.AVAILABLE,
                description="Controlled local file and folder operations: rename, copy, move, and delete",
                reason=None,
            ),
            _email_capability(),
        ]
        for cap in default_items:
            self._capabilities[cap.name] = cap

    def refresh_email_availability(self) -> SystemCapability:
        """Re-check whether Gmail is usable and update the capability.

        Unlike every other capability here, this one changes while MJ is running - the
        user can connect or disconnect an account at any time - and the system prompt is
        built from these entries. Without a refresh, MJ would keep telling the user it
        cannot read their email for the rest of the session after they just connected it.
        """
        capability = _email_capability()
        self._capabilities[capability.name] = capability
        return capability

    def register_capability(self, capability: SystemCapability) -> None:
        """Register or override a specific system capability."""
        self._capabilities[capability.name] = capability

    def set_availability(
        self,
        name: str,
        available: bool,
        state: CapabilityState = CapabilityState.AVAILABLE,
        reason: str | None = None,
    ) -> None:
        """Update operational availability for a capability."""
        if name in self._capabilities:
            cap = self._capabilities[name]
            cap.available = available
            cap.state = state
            cap.reason = reason
        else:
            self._capabilities[name] = SystemCapability(
                name=name,
                available=available,
                state=state,
                description=f"Custom capability '{name}'",
                reason=reason,
            )

    def is_available(self, name: str) -> bool:
        """Check whether a capability is currently available for execution."""
        cap = self._capabilities.get(name)
        return cap.available if cap else False

    def get_capabilities(self) -> dict[str, SystemCapability]:
        """Return shallow copy of all registered system capabilities."""
        return dict(self._capabilities)

    def get_available_capabilities(self) -> list[SystemCapability]:
        """Return list of all currently available system capabilities."""
        return [cap for cap in self._capabilities.values() if cap.available]

    def get_capability(self, name: str) -> SystemCapability | None:
        """Retrieve capability metadata by name."""
        return self._capabilities.get(name)


_default_capability_registry: CapabilityRegistry | None = None


def get_default_capability_registry() -> CapabilityRegistry:
    """Return singleton CapabilityRegistry instance."""
    global _default_capability_registry
    if _default_capability_registry is None:
        _default_capability_registry = CapabilityRegistry()
    return _default_capability_registry

