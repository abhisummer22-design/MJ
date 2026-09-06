"""Comprehensive Unit and Security Tests for Phase 2.8 Windows Display Brightness Control."""

import asyncio

import pytest

from mj.domain.enums import RiskLevel, VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.errors import ToolArgumentInvalidError
from mj.execution.models import ExecutionContext
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.tools.registry import ToolRegistry
from mj.tools.system.adapters.fake import FakeSystemAdapter
from mj.tools.system.brightness_control import (
    BrightnessControlTool,
    GetBrightnessTool,
    SetBrightnessTool,
)
from mj.tools.system.display import (
    BrightnessAction,
    BrightnessControlArgs,
    BrightnessDeviceUnavailableError,
    BrightnessNotSupportedError,
    BrightnessState,
    BrightnessStateVerifier,
    DisplayBrightnessService,
    FakeDisplayBrightnessProvider,
    MultiMonitorBrightnessNotSupportedError,
)
from mj.verification.observer import SystemObserver
from mj.verification.strategies import BrightnessVerificationStrategy

# =========================================================================
# 1. Validation Tests (1-9)
# =========================================================================

def test_brightness_args_validation_set_valid_values():
    args0 = BrightnessControlArgs(action=BrightnessAction.SET, value=0)
    assert args0.value == 0.0

    args100 = BrightnessControlArgs(action=BrightnessAction.SET, value=100)
    assert args100.value == 100.0

    args50 = BrightnessControlArgs(action=BrightnessAction.SET, value=50)
    assert args50.value == 50.0


def test_brightness_args_validation_rejects_out_of_bounds():
    with pytest.raises(ValueError, match="between 0 and 100"):
        BrightnessControlArgs(action=BrightnessAction.SET, value=-1)

    with pytest.raises(ValueError, match="between 0 and 100"):
        BrightnessControlArgs(action=BrightnessAction.SET, value=101)


def test_brightness_args_validation_rejects_nan_and_infinity():
    with pytest.raises(ValueError, match="NaN or Infinity"):
        BrightnessControlArgs(action=BrightnessAction.SET, value=float("nan"))

    with pytest.raises(ValueError, match="NaN or Infinity"):
        BrightnessControlArgs(action=BrightnessAction.SET, value=float("inf"))


def test_brightness_args_validation_rejects_missing_value_for_set():
    with pytest.raises(ValueError, match="requires a numeric 'value'"):
        BrightnessControlArgs(action=BrightnessAction.SET, value=None)


def test_brightness_args_validation_accepts_get_without_value():
    args = BrightnessControlArgs(action=BrightnessAction.GET)
    assert args.action == BrightnessAction.GET
    assert args.value is None


# =========================================================================
# 2. Relative Operations Tests (10-14)
# =========================================================================

@pytest.mark.asyncio
async def test_brightness_increase_relative_delta():
    fake = FakeDisplayBrightnessProvider(initial_brightness=40, is_supported=True)
    service = DisplayBrightnessService(provider=fake)

    res = await service.execute_action(action=BrightnessAction.INCREASE, value=15)
    assert res.brightness == 55
    assert res.previous_brightness == 40
    assert res.verified is True


@pytest.mark.asyncio
async def test_brightness_decrease_relative_delta():
    fake = FakeDisplayBrightnessProvider(initial_brightness=60, is_supported=True)
    service = DisplayBrightnessService(provider=fake)

    res = await service.execute_action(action=BrightnessAction.DECREASE, value=25)
    assert res.brightness == 35
    assert res.previous_brightness == 60
    assert res.verified is True


@pytest.mark.asyncio
async def test_brightness_increase_clamped_at_100():
    fake = FakeDisplayBrightnessProvider(initial_brightness=95, is_supported=True)
    service = DisplayBrightnessService(provider=fake)

    res = await service.execute_action(action=BrightnessAction.INCREASE, value=20)
    assert res.brightness == 100


@pytest.mark.asyncio
async def test_brightness_decrease_clamped_at_0():
    fake = FakeDisplayBrightnessProvider(initial_brightness=5, is_supported=True)
    service = DisplayBrightnessService(provider=fake)

    res = await service.execute_action(action=BrightnessAction.DECREASE, value=20)
    assert res.brightness == 0


@pytest.mark.asyncio
async def test_brightness_default_step_applied_when_none():
    fake = FakeDisplayBrightnessProvider(initial_brightness=50, is_supported=True)
    service = DisplayBrightnessService(provider=fake)

    res = await service.execute_action(action=BrightnessAction.INCREASE, value=None)
    assert res.brightness == 60  # Default +10

    res2 = await service.execute_action(action=BrightnessAction.DECREASE, value=None)
    assert res2.brightness == 50  # Default -10


# =========================================================================
# 3. Capability & Hardware Support Tests (15-18)
# =========================================================================

@pytest.mark.asyncio
async def test_supported_display_capability():
    fake = FakeDisplayBrightnessProvider(initial_brightness=70, is_supported=True)
    service = DisplayBrightnessService(provider=fake)

    res = await service.execute_action(action=BrightnessAction.GET)
    assert res.supported is True
    assert res.brightness == 70
    assert res.status == "COMPLETED"


@pytest.mark.asyncio
async def test_unsupported_display_get_returns_clean_status():
    fake = FakeDisplayBrightnessProvider(is_supported=False)
    service = DisplayBrightnessService(provider=fake)

    res = await service.execute_action(action=BrightnessAction.GET)
    assert res.supported is False
    assert res.brightness is None
    assert res.status == "FAILED"
    assert res.error_code == "BRIGHTNESS_NOT_SUPPORTED"


@pytest.mark.asyncio
async def test_unsupported_display_mutation_raises_structured_error():
    fake = FakeDisplayBrightnessProvider(is_supported=False)
    service = DisplayBrightnessService(provider=fake)

    with pytest.raises(BrightnessNotSupportedError):
        await service.execute_action(action=BrightnessAction.SET, value=50)


def test_multimonitor_error():
    err = MultiMonitorBrightnessNotSupportedError(3)
    assert "3 monitors" in err.message
    assert err.brightness_error_code == "MULTI_MONITOR_BRIGHTNESS_NOT_SUPPORTED"


# =========================================================================
# 4. Adapter & Error Handling Tests (19-24)
# =========================================================================

@pytest.mark.asyncio
async def test_get_brightness_success():
    fake = FakeDisplayBrightnessProvider(initial_brightness=45, is_supported=True)
    service = DisplayBrightnessService(provider=fake)
    state = await service.get_state()
    assert state.brightness == 45
    assert state.supported is True


@pytest.mark.asyncio
async def test_set_brightness_success():
    fake = FakeDisplayBrightnessProvider(initial_brightness=10, is_supported=True)
    service = DisplayBrightnessService(provider=fake)
    res = await service.execute_action(action="set", value=80)
    assert res.brightness == 80


@pytest.mark.asyncio
async def test_display_device_unavailable_error():
    fake = FakeDisplayBrightnessProvider()
    fake.should_fail_device = True
    service = DisplayBrightnessService(provider=fake)

    with pytest.raises(BrightnessDeviceUnavailableError):
        await service.execute_action(action="get")


# =========================================================================
# 5. Verification Tests (25-29)
# =========================================================================

def test_verifier_exact_and_tolerance():
    verifier = BrightnessStateVerifier()
    obs_state = BrightnessState(brightness=51, supported=True)
    res = verifier.verify_action(action=BrightnessAction.SET, observed_state=obs_state, requested_value=50)
    assert res.status == VerificationStatus.VERIFIED
    assert res.verified is True


def test_verifier_mismatch_fails():
    verifier = BrightnessStateVerifier()
    obs_state = BrightnessState(brightness=20, supported=True)
    res = verifier.verify_action(action=BrightnessAction.SET, observed_state=obs_state, requested_value=80)
    assert res.status == VerificationStatus.FAILED


def test_verifier_unsupported_display():
    verifier = BrightnessStateVerifier()
    obs_state = BrightnessState(brightness=None, supported=False)
    res_get = verifier.verify_action(action=BrightnessAction.GET, observed_state=obs_state)
    assert res_get.status == VerificationStatus.VERIFIED

    res_set = verifier.verify_action(action=BrightnessAction.SET, observed_state=obs_state, requested_value=50)
    assert res_set.status == VerificationStatus.FAILED


# =========================================================================
# 6. Tool Execution & Aliases Tests (30-33)
# =========================================================================

@pytest.mark.asyncio
async def test_brightness_control_tool_execution():
    fake = FakeDisplayBrightnessProvider(initial_brightness=30, is_supported=True)
    service = DisplayBrightnessService(provider=fake)
    tool = BrightnessControlTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {"action": "set", "value": 75})
    assert res["brightness"] == 75
    assert res["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_get_brightness_tool_alias():
    fake = FakeDisplayBrightnessProvider(initial_brightness=65, is_supported=True)
    service = DisplayBrightnessService(provider=fake)
    tool = GetBrightnessTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {})
    assert res["brightness"] == 65


@pytest.mark.asyncio
async def test_set_brightness_tool_alias():
    fake = FakeDisplayBrightnessProvider(initial_brightness=10, is_supported=True)
    service = DisplayBrightnessService(provider=fake)
    tool = SetBrightnessTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {"brightness": 90})
    assert res["brightness"] == 90


@pytest.mark.asyncio
async def test_set_brightness_tool_percentage_alias():
    """Verified live: Gemini Live's function-calling sends 'percentage' for this tool."""
    fake = FakeDisplayBrightnessProvider(initial_brightness=10, is_supported=True)
    service = DisplayBrightnessService(provider=fake)
    tool = SetBrightnessTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {"percentage": 55})
    assert res["brightness"] == 55


def test_default_brightness_step_not_exposed_in_schema():
    """DEFAULT_BRIGHTNESS_STEP was a plain field, not a ClassVar - it leaked into the JSON
    schema every LLM function-calling declaration is built from (mj/voice/tool_bridge.py),
    exposed as if it were a real, settable argument."""
    schema = BrightnessControlArgs.model_json_schema()
    assert "DEFAULT_BRIGHTNESS_STEP" not in schema.get("properties", {})


# =========================================================================
# 7. Concurrency Serialization Tests (34)
# =========================================================================

@pytest.mark.asyncio
async def test_brightness_concurrency_serialization():
    fake = FakeDisplayBrightnessProvider(initial_brightness=50, is_supported=True)
    service = DisplayBrightnessService(provider=fake)

    await asyncio.gather(
        service.execute_action(BrightnessAction.INCREASE, 10),
        service.execute_action(BrightnessAction.INCREASE, 10),
    )
    final_state = await service.get_state()
    assert final_state.brightness == 70


# =========================================================================
# 8. Permission & Registry Integration Tests
# =========================================================================

def test_permission_engine_allows_brightness_control():
    perm = PermissionEngine()
    decision = perm.evaluate(
        PermissionEvaluationInput(
            tool_name="system.brightness_control",
            target="primary_display",
            action_arguments={"action": "set", "value": 50},
        )
    )
    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.LOW
    assert decision.requires_confirmation is False


def test_tool_registry_contains_brightness_tools():
    reg = ToolRegistry()
    bright_tool = BrightnessControlTool()
    get_tool = GetBrightnessTool()
    set_tool = SetBrightnessTool()
    reg.register(bright_tool)
    reg.register(get_tool)
    reg.register(set_tool)

    assert reg.has("system.brightness_control")
    assert reg.has("system.get_brightness")
    assert reg.has("system.set_brightness")


# =========================================================================
# 9. Verification Strategy Tests
# =========================================================================

@pytest.mark.asyncio
async def test_brightness_verification_strategy():
    strategy = BrightnessVerificationStrategy()
    observer = SystemObserver()

    tool_call = ToolCall(
        call_id="call_1",
        tool_name="system.brightness_control",
        arguments={"action": "set", "value": 40},
    )
    tool_result = ToolResult(
        call_id="call_1",
        tool_name="system.brightness_control",
        success=True,
        data={"brightness": 40, "supported": True, "verified": True},
    )

    verif = await strategy.verify(tool_call, tool_result, observer)
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.verified is True


# =========================================================================
# 10. Security & Injection Tests (Section 40)
# =========================================================================

def test_security_rejects_command_injection_in_brightness_action():
    with pytest.raises(ValueError, match="Invalid brightness action"):
        BrightnessControlArgs(action="set; calc.exe", value=50)

    with pytest.raises(ValueError, match="Invalid brightness action"):
        BrightnessControlArgs(action="get | powershell", value=50)


def test_security_rejects_command_injection_in_brightness_value():
    with pytest.raises(ValueError, match="Must be a numeric value"):
        BrightnessControlArgs(action="set", value="50 && whoami")


@pytest.mark.asyncio
async def test_tool_execution_catches_invalid_brightness_arguments():
    tool = BrightnessControlTool()
    ctx = ExecutionContext(request_id="req_1", session_id="s_1")

    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"action": "set", "value": 150})


@pytest.mark.asyncio
async def test_fake_system_adapter_brightness_operations():
    adapter = FakeSystemAdapter()
    res_get = await adapter.get_brightness()
    assert res_get.success is True
    assert res_get.data["brightness"] == 60

    res_set = await adapter.set_brightness(75)
    assert res_set.success is True
    assert res_set.data["brightness"] == 75

    res_control = await adapter.brightness_control("increase", value=10)
    assert res_control.success is True
    assert res_control.data["supported"] is True
