"""Unit tests for Dynamic Capability Registry in System Prompt (P0-3)."""

import pytest

import sys
from mj.ai.prompt import (
    build_chat_messages,
    build_system_prompt,
    get_connected_capabilities,
    get_planned_capabilities,
)
from mj.tools.system.capabilities import CapabilityRegistry
from mj.tools.system.models import CapabilityState, SystemCapability


def test_dynamic_prompt_populated_registry():
    """Default populated CapabilityRegistry lists connected capabilities and planned capabilities."""
    reg = CapabilityRegistry()
    connected = get_connected_capabilities(reg)
    planned = get_planned_capabilities(reg)

    assert len(connected) >= 7
    assert any("application" in c.lower() for c in connected)
    assert any("volume" in c.lower() for c in connected)
    assert any("brightness" in c.lower() for c in connected)
    assert any("process" in c.lower() for c in connected)
    assert any("task manager" in c.lower() for c in connected)

    if sys.platform == "win32":
        assert any("window" in c.lower() for c in connected)

    prompt = build_system_prompt(reg)
    assert "These capabilities are connected and can actually be performed right now:" in prompt
    assert "Windows application control" in prompt
    assert "Windows volume control" in prompt


def test_dynamic_prompt_empty_registry():
    """When capability registry has no available capabilities, prompt falls back safely."""
    empty_reg = CapabilityRegistry()
    # Disable all capabilities
    for cap_name in list(empty_reg.get_capabilities().keys()):
        empty_reg.set_availability(cap_name, available=False, state=CapabilityState.UNAVAILABLE)

    connected = get_connected_capabilities(empty_reg)
    assert len(connected) == 0

    prompt = build_system_prompt(empty_reg)
    assert "No execution tools are connected right now." in prompt
    assert "You cannot actually perform any action on the user's computer" in prompt


def test_dynamic_prompt_disabled_capability():
    """Disabling an existing capability shifts it from connected to planned."""
    reg = CapabilityRegistry()
    reg.set_availability("audio", available=False, state=CapabilityState.UNAVAILABLE, reason="No audio device")

    connected = get_connected_capabilities(reg)
    planned = get_planned_capabilities(reg)

    assert not any("volume control" in c.lower() for c in connected)
    assert any("volume control" in p.lower() for p in planned)

    prompt = build_system_prompt(reg)
    assert "Windows volume control" not in prompt.split("These capabilities are connected")[1].split("These capabilities are part")[0]


def test_dynamic_prompt_dynamically_added_capability():
    """Adding a new capability at runtime immediately reflects in generated prompt."""
    reg = CapabilityRegistry()
    reg.register_capability(
        SystemCapability(
            name="custom_hardware",
            available=True,
            state=CapabilityState.AVAILABLE,
            description="Custom external hardware control",
        )
    )

    connected = get_connected_capabilities(reg)
    assert any("custom external hardware" in c.lower() for c in connected)

    prompt = build_system_prompt(reg)
    assert "Custom external hardware control" in prompt


def test_build_chat_messages_includes_dynamic_prompt():
    """build_chat_messages prepends system prompt with dynamic capabilities."""
    reg = CapabilityRegistry()
    messages = build_chat_messages(fallback_user_text="Hello", capability_registry=reg)

    assert len(messages) == 2
    assert messages[0].role == "system"
    assert "These capabilities are connected" in messages[0].content
    assert messages[1].role == "user"
    assert messages[1].content == "Hello"


def test_build_system_prompt_with_memory_context():
    """Relevant remembered facts are rendered as an extra system-prompt block."""
    prompt = build_system_prompt(memory_context=[{"content": "Primary browser is Chrome."}])
    assert "WHAT YOU REMEMBER ABOUT THE USER" in prompt
    assert "Primary browser is Chrome." in prompt


def test_build_system_prompt_without_memory_context_unchanged():
    """No memory_context means no memory block - default prompt output is untouched."""
    assert "WHAT YOU REMEMBER ABOUT THE USER" not in build_system_prompt()
    assert "WHAT YOU REMEMBER ABOUT THE USER" not in build_system_prompt(memory_context=[])


def test_build_chat_messages_includes_memory_context():
    """build_chat_messages threads memory_context into the system prompt."""
    messages = build_chat_messages(
        fallback_user_text="What browser do I use?",
        memory_context=[{"content": "Primary browser is Chrome."}],
    )
    assert messages[0].role == "system"
    assert "Primary browser is Chrome." in messages[0].content
