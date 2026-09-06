"""Comprehensive Unit and Security Tests for Phase 2.7 Windows Volume Control."""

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
from mj.tools.system.audio import (
    AudioDeviceUnavailableError,
    AudioVolumeService,
    FakeAudioProvider,
    VolumeAction,
    VolumeControlArgs,
    VolumeState,
    VolumeStateVerifier,
)
from mj.tools.system.volume_control import (
    GetVolumeTool,
    SetVolumeTool,
    VolumeControlTool,
)
from mj.verification.observer import SystemObserver
from mj.verification.strategies import VolumeVerificationStrategy

# =========================================================================
# 1. Validation Tests (1-9)
# =========================================================================

def test_volume_args_validation_set_valid_values():
    args0 = VolumeControlArgs(action=VolumeAction.SET, value=0)
    assert args0.value == 0.0

    args100 = VolumeControlArgs(action=VolumeAction.SET, value=100)
    assert args100.value == 100.0

    args50 = VolumeControlArgs(action=VolumeAction.SET, value=50)
    assert args50.value == 50.0


def test_volume_args_validation_rejects_out_of_bounds():
    with pytest.raises(ValueError, match="between 0 and 100"):
        VolumeControlArgs(action=VolumeAction.SET, value=-1)

    with pytest.raises(ValueError, match="between 0 and 100"):
        VolumeControlArgs(action=VolumeAction.SET, value=101)


def test_volume_args_validation_rejects_nan_and_infinity():
    with pytest.raises(ValueError, match="NaN or Infinity"):
        VolumeControlArgs(action=VolumeAction.SET, value=float("nan"))

    with pytest.raises(ValueError, match="NaN or Infinity"):
        VolumeControlArgs(action=VolumeAction.SET, value=float("inf"))


def test_volume_args_validation_rejects_missing_value_for_set():
    with pytest.raises(ValueError, match="requires a numeric 'value'"):
        VolumeControlArgs(action=VolumeAction.SET, value=None)


def test_volume_args_validation_accepts_get_without_value():
    args = VolumeControlArgs(action=VolumeAction.GET)
    assert args.action == VolumeAction.GET
    assert args.value is None


# =========================================================================
# 2. Relative Operations Tests (10-15)
# =========================================================================

@pytest.mark.asyncio
async def test_volume_increase_relative_delta():
    fake = FakeAudioProvider(initial_volume=40, initial_muted=False)
    service = AudioVolumeService(provider=fake)

    res = await service.execute_action(action=VolumeAction.INCREASE, value=15)
    assert res.volume == 55
    assert res.previous_volume == 40
    assert res.verified is True


@pytest.mark.asyncio
async def test_volume_decrease_relative_delta():
    fake = FakeAudioProvider(initial_volume=60, initial_muted=False)
    service = AudioVolumeService(provider=fake)

    res = await service.execute_action(action=VolumeAction.DECREASE, value=25)
    assert res.volume == 35
    assert res.previous_volume == 60
    assert res.verified is True


@pytest.mark.asyncio
async def test_volume_increase_clamped_at_100():
    fake = FakeAudioProvider(initial_volume=95, initial_muted=False)
    service = AudioVolumeService(provider=fake)

    res = await service.execute_action(action=VolumeAction.INCREASE, value=20)
    assert res.volume == 100


@pytest.mark.asyncio
async def test_volume_decrease_clamped_at_0():
    fake = FakeAudioProvider(initial_volume=5, initial_muted=False)
    service = AudioVolumeService(provider=fake)

    res = await service.execute_action(action=VolumeAction.DECREASE, value=20)
    assert res.volume == 0


@pytest.mark.asyncio
async def test_volume_default_step_applied_when_none():
    fake = FakeAudioProvider(initial_volume=50, initial_muted=False)
    service = AudioVolumeService(provider=fake)

    res = await service.execute_action(action=VolumeAction.INCREASE, value=None)
    assert res.volume == 60  # Default +10

    res2 = await service.execute_action(action=VolumeAction.DECREASE, value=None)
    assert res2.volume == 50  # Default -10


# =========================================================================
# 3. Mute / Unmute Tests (16-18)
# =========================================================================

@pytest.mark.asyncio
async def test_volume_mute_and_unmute():
    fake = FakeAudioProvider(initial_volume=70, initial_muted=False)
    service = AudioVolumeService(provider=fake)

    res_mute = await service.execute_action(action=VolumeAction.MUTE)
    assert res_mute.muted is True
    assert res_mute.volume == 70  # Volume preserved

    res_unmute = await service.execute_action(action=VolumeAction.UNMUTE)
    assert res_unmute.muted is False
    assert res_unmute.volume == 70


# =========================================================================
# 4. Adapter & Error Handling Tests (19-24)
# =========================================================================

@pytest.mark.asyncio
async def test_get_volume_success():
    fake = FakeAudioProvider(initial_volume=45, initial_muted=False)
    service = AudioVolumeService(provider=fake)
    state = await service.get_state()
    assert state.volume == 45
    assert state.muted is False


@pytest.mark.asyncio
async def test_set_volume_success():
    fake = FakeAudioProvider(initial_volume=10, initial_muted=False)
    service = AudioVolumeService(provider=fake)
    res = await service.execute_action(action="set", value=80)
    assert res.volume == 80


@pytest.mark.asyncio
async def test_audio_device_unavailable_error():
    fake = FakeAudioProvider()
    fake.should_fail_device = True
    service = AudioVolumeService(provider=fake)

    with pytest.raises(AudioDeviceUnavailableError):
        await service.execute_action(action="get")


# =========================================================================
# 5. Verification Tests (25-29)
# =========================================================================

def test_verifier_exact_and_tolerance():
    verifier = VolumeStateVerifier()
    obs_state = VolumeState(volume=51, muted=False)
    # Requested 50 with 1% rounding diff is within default tolerance 2%
    res = verifier.verify_action(action=VolumeAction.SET, observed_state=obs_state, requested_value=50)
    assert res.status == VerificationStatus.VERIFIED
    assert res.verified is True


def test_verifier_mismatch_fails():
    verifier = VolumeStateVerifier()
    obs_state = VolumeState(volume=20, muted=False)
    res = verifier.verify_action(action=VolumeAction.SET, observed_state=obs_state, requested_value=80)
    assert res.status == VerificationStatus.FAILED


def test_verifier_mute_and_unmute():
    verifier = VolumeStateVerifier()
    obs_muted = VolumeState(volume=50, muted=True)
    obs_unmuted = VolumeState(volume=50, muted=False)

    assert verifier.verify_action(VolumeAction.MUTE, obs_muted).status == VerificationStatus.VERIFIED
    assert verifier.verify_action(VolumeAction.MUTE, obs_unmuted).status == VerificationStatus.FAILED

    assert verifier.verify_action(VolumeAction.UNMUTE, obs_unmuted).status == VerificationStatus.VERIFIED
    assert verifier.verify_action(VolumeAction.UNMUTE, obs_muted).status == VerificationStatus.FAILED


# =========================================================================
# 6. Tool Execution & Aliases Tests (30-33)
# =========================================================================

@pytest.mark.asyncio
async def test_volume_control_tool_execution():
    fake = FakeAudioProvider(initial_volume=30, initial_muted=False)
    service = AudioVolumeService(provider=fake)
    tool = VolumeControlTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {"action": "set", "value": 75})
    assert res["volume"] == 75
    assert res["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_get_volume_tool_alias():
    fake = FakeAudioProvider(initial_volume=65, initial_muted=False)
    service = AudioVolumeService(provider=fake)
    tool = GetVolumeTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {})
    assert res["volume"] == 65


@pytest.mark.asyncio
async def test_set_volume_tool_alias():
    fake = FakeAudioProvider(initial_volume=10, initial_muted=False)
    service = AudioVolumeService(provider=fake)
    tool = SetVolumeTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {"volume": 90})
    assert res["volume"] == 90


@pytest.mark.asyncio
async def test_set_volume_tool_percentage_alias():
    """Verified live: Gemini Live's function-calling sends 'percentage' for some phrasings."""
    fake = FakeAudioProvider(initial_volume=10, initial_muted=False)
    service = AudioVolumeService(provider=fake)
    tool = SetVolumeTool(service=service)

    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(ctx, {"percentage": 55})
    assert res["volume"] == 55


def test_default_volume_step_not_exposed_in_schema():
    """DEFAULT_VOLUME_STEP was a plain field, not a ClassVar - it leaked into the JSON schema
    every LLM function-calling declaration is built from (mj/voice/tool_bridge.py), exposed
    as if it were a real, settable argument."""
    schema = VolumeControlArgs.model_json_schema()
    assert "DEFAULT_VOLUME_STEP" not in schema.get("properties", {})


# =========================================================================
# 7. Concurrency Serialization Tests (34)
# =========================================================================

@pytest.mark.asyncio
async def test_concurrency_serialization():
    fake = FakeAudioProvider(initial_volume=50, initial_muted=False)
    service = AudioVolumeService(provider=fake)

    # Launch two concurrent relative mutations
    await asyncio.gather(
        service.execute_action(VolumeAction.INCREASE, 10),
        service.execute_action(VolumeAction.INCREASE, 10),
    )
    # With serialization, final volume should be 70 (50 + 10 + 10)
    final_state = await service.get_state()
    assert final_state.volume == 70


# =========================================================================
# 8. Permission & Registry Integration Tests
# =========================================================================

def test_permission_engine_allows_volume_control():
    perm = PermissionEngine()
    decision = perm.evaluate(
        PermissionEvaluationInput(
            tool_name="system.volume_control",
            target="master_volume",
            action_arguments={"action": "set", "value": 50},
        )
    )
    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.LOW
    assert decision.requires_confirmation is False


def test_tool_registry_contains_volume_tools():
    reg = ToolRegistry()
    vol_tool = VolumeControlTool()
    get_tool = GetVolumeTool()
    set_tool = SetVolumeTool()
    reg.register(vol_tool)
    reg.register(get_tool)
    reg.register(set_tool)

    assert reg.has("system.volume_control")
    assert reg.has("system.get_volume")
    assert reg.has("system.set_volume")


# =========================================================================
# 9. Verification Strategy Tests
# =========================================================================

@pytest.mark.asyncio
async def test_volume_verification_strategy():
    strategy = VolumeVerificationStrategy()
    observer = SystemObserver()

    tool_call = ToolCall(
        call_id="call_1",
        tool_name="system.volume_control",
        arguments={"action": "set", "value": 40},
    )
    tool_result = ToolResult(
        call_id="call_1",
        tool_name="system.volume_control",
        success=True,
        data={"volume": 40, "muted": False, "verified": True},
    )

    verif = await strategy.verify(tool_call, tool_result, observer)
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.verified is True


# =========================================================================
# 10. Security & Injection Tests (Section 39)
# =========================================================================

def test_security_rejects_command_injection_in_action():
    with pytest.raises(ValueError, match="Invalid volume action"):
        VolumeControlArgs(action="set; calc.exe", value=50)

    with pytest.raises(ValueError, match="Invalid volume action"):
        VolumeControlArgs(action="get | powershell", value=50)


def test_security_rejects_command_injection_in_value():
    with pytest.raises(ValueError, match="Must be a numeric value"):
        VolumeControlArgs(action="set", value="50 && whoami")


@pytest.mark.asyncio
async def test_tool_execution_catches_invalid_arguments():
    # Argument validation must reject value=150 before any audio device is touched, so this
    # uses a fake provider like the other execute()-calling tests - a machine with no audio
    # device (e.g. a CI runner) must not be a prerequisite for a pure validation test.
    fake = FakeAudioProvider(initial_volume=30, initial_muted=False)
    tool = VolumeControlTool(service=AudioVolumeService(provider=fake))
    ctx = ExecutionContext(request_id="req_1", session_id="s_1")

    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"action": "set", "value": 150})


@pytest.mark.asyncio
async def test_fake_system_adapter_volume_operations():
    adapter = FakeSystemAdapter()
    res_get = await adapter.get_volume()
    assert res_get.success is True
    assert res_get.data["volume"] == 50

    res_set = await adapter.set_volume(75)
    assert res_set.success is True
    assert res_set.data["volume"] == 75

    res_control = await adapter.volume_control("mute")
    assert res_control.success is True
    assert res_control.data["muted"] is True

