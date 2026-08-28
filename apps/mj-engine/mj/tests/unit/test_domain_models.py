"""Unit tests for Core Domain Models (Phase 1 / Step 1.1)."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from mj.domain import (
    ConfirmationRequest,
    ConfirmationStatus,
    DecisionType,
    DomainError,
    Intent,
    IntentEntity,
    IntentType,
    Memory,
    MemoryCategory,
    ReasoningDecision,
    RiskLevel,
    Task,
    TaskPriority,
    TaskStatus,
    TaskStep,
    TaskStepStatus,
    ToolCall,
    ToolResult,
    ToolStatus,
    VerificationStatus,
)

# ==========================================
# 1. Intent Model Tests
# ==========================================


def test_intent_valid_creation():
    """Intent instantiates and serializes correctly."""
    intent = Intent(
        intent_type=IntentType.SYSTEM_ACTION,
        confidence=0.95,
        entities={"application": "notepad", "action": "open"},
        raw_text="Notepad kholo",
        source="voice",
    )
    assert intent.intent_type == IntentType.SYSTEM_ACTION
    assert intent.confidence == 0.95
    assert intent.entities["application"] == "notepad"
    assert intent.raw_text == "Notepad kholo"
    assert intent.created_at is not None

    # Serialization round-trip
    dumped_json = intent.model_dump_json()
    reloaded = Intent.model_validate_json(dumped_json)
    assert reloaded.intent_type == intent.intent_type
    assert reloaded.entities == intent.entities
    assert reloaded.raw_text == intent.raw_text


def test_intent_invalid_confidence():
    """Intent confidence must be bounded in [0.0, 1.0]."""
    with pytest.raises(ValidationError):
        Intent(raw_text="Test", confidence=1.5)

    with pytest.raises(ValidationError):
        Intent(raw_text="Test", confidence=-0.1)


def test_intent_entity_model():
    """IntentEntity supports granular entity extraction with confidence."""
    entity = IntentEntity(name="search_query", value="weather in Tokyo", confidence=0.88)
    assert entity.name == "search_query"
    assert entity.value == "weather in Tokyo"
    assert entity.confidence == 0.88


# ==========================================
# 2. ReasoningDecision Model Tests
# ==========================================


def test_reasoning_decision_creation():
    """ReasoningDecision captures planning contracts cleanly."""
    decision = ReasoningDecision(
        decision_type=DecisionType.SYSTEM_TOOL,
        goal="Launch Notepad text editor for user",
        intent=Intent(intent_type=IntentType.SYSTEM_ACTION, raw_text="open notepad"),
        entities={"application": "notepad"},
        tools_required=["system.open_application"],
        risk_level=RiskLevel.LOW,
        confirmation_required=False,
        verification_strategy="check_process_running",
        confidence=0.99,
        reasoning_summary="Direct application launch via system tool",
    )
    assert decision.decision_type == DecisionType.SYSTEM_TOOL
    assert decision.goal == "Launch Notepad text editor for user"
    assert decision.tools_required == ["system.open_application"]
    assert decision.risk_level == RiskLevel.LOW
    assert decision.confirmation_required is False

    # Serialization
    dumped = decision.model_dump()
    assert dumped["decision_type"] == "SYSTEM_TOOL"
    assert dumped["risk_level"] == "LOW"


def test_reasoning_decision_invalid_type():
    """Invalid decision_type string raises ValidationError."""
    with pytest.raises(ValidationError):
        ReasoningDecision.model_validate({"decision_type": "NON_EXISTENT_DECISION", "goal": "Some goal"})


# ==========================================
# 3. ToolCall Model Tests
# ==========================================


def test_tool_call_valid_and_no_executable_code():
    """ToolCall represents a structured invocation request without executable scripts."""
    call = ToolCall(
        call_id="call-001",
        tool_name="system.open_application",
        arguments={"application": "notepad"},
        task_id="task-100",
        step_id="step-001",
    )
    assert call.call_id == "call-001"
    assert call.tool_name == "system.open_application"
    assert call.arguments == {"application": "notepad"}
    assert call.task_id == "task-100"

    # Verify model fields do not contain shell/script code execution fields
    field_names = set(ToolCall.model_fields.keys())
    forbidden_fields = {"python_code", "shell_command", "powershell_script", "script_content"}
    assert field_names.isdisjoint(forbidden_fields)


def test_tool_call_empty_id_raises():
    """Empty call_id or tool_name fails validation."""
    with pytest.raises(ValidationError):
        ToolCall(call_id="", tool_name="system.open_application")

    with pytest.raises(ValidationError):
        ToolCall(call_id="call-1", tool_name="")


# ==========================================
# 4. ToolResult Model Tests
# ==========================================


def test_tool_result_success_and_verified():
    """ToolResult captures success payload and verification status."""
    result = ToolResult(
        call_id="call-001",
        tool_name="system.open_application",
        status=ToolStatus.SUCCESS,
        success=True,
        data={"process_id": 1234, "status": "running"},
        verification_status=VerificationStatus.VERIFIED,
        duration_ms=45.2,
    )
    assert result.success is True
    assert result.status == ToolStatus.SUCCESS
    assert result.verification_status == VerificationStatus.VERIFIED
    assert result.data["process_id"] == 1234
    assert result.duration_ms == 45.2


def test_tool_result_failure_with_domain_error():
    """ToolResult captures failure code and structured DomainError."""
    err = DomainError(
        code="APP_NOT_FOUND",
        message="Application 'unknown_app.exe' was not found on path.",
        details={"path": "C:\\Windows\\unknown_app.exe"},
        retryable=False,
        user_action_required=True,
    )
    result = ToolResult(
        call_id="call-002",
        tool_name="system.open_application",
        status=ToolStatus.FAILED,
        success=False,
        error=err,
        verification_status=VerificationStatus.FAILED,
        retryable=False,
    )
    assert result.success is False
    assert result.status == ToolStatus.FAILED
    assert result.error is not None
    assert result.error.code == "APP_NOT_FOUND"
    assert result.error.user_action_required is True


# ==========================================
# 5. Task & TaskStep Model Tests
# ==========================================


def test_task_multi_step_workflow():
    """Task with ordered TaskSteps represents multi-step planning."""
    step1 = TaskStep(
        step_id="step-1",
        task_id="task-browse-1",
        sequence=0,
        description="Navigate to website",
        status=TaskStepStatus.COMPLETED,
        tool_call=ToolCall(
            call_id="call-b1",
            tool_name="browser.navigate",
            arguments={"url": "https://news.ycombinator.com"},
        ),
        tool_result=ToolResult(
            call_id="call-b1",
            tool_name="browser.navigate",
            status=ToolStatus.SUCCESS,
            success=True,
            data={"title": "Hacker News"},
        ),
    )

    step2 = TaskStep(
        step_id="step-2",
        task_id="task-browse-1",
        sequence=1,
        description="Extract top headline",
        status=TaskStepStatus.PENDING,
        tool_call=ToolCall(
            call_id="call-b2",
            tool_name="browser.extract_text",
            arguments={"selector": ".titleline > a"},
        ),
    )

    task = Task(
        task_id="task-browse-1",
        session_id="session-user-1",
        user_request="Read top Hacker News headline",
        status=TaskStatus.RUNNING,
        priority=TaskPriority.HIGH,
        steps=[step1, step2],
        current_step_id="step-2",
    )

    assert task.task_id == "task-browse-1"
    assert task.status == TaskStatus.RUNNING
    assert len(task.steps) == 2
    assert task.steps[0].sequence == 0
    assert task.steps[1].sequence == 1
    assert task.steps[0].status == TaskStepStatus.COMPLETED
    assert task.steps[1].status == TaskStepStatus.PENDING

    # Serialization round-trip
    dumped_json = task.model_dump_json()
    reloaded = Task.model_validate_json(dumped_json)
    assert len(reloaded.steps) == 2
    assert reloaded.steps[0].tool_call.arguments["url"] == "https://news.ycombinator.com"


# ==========================================
# 6. Memory Model Tests
# ==========================================


def test_memory_lifecycle_and_validation():
    """Memory records user facts, importance score, and expiration."""
    mem = Memory(
        memory_id="mem-001",
        category=MemoryCategory.PREFERENCE,
        content="User prefers dark theme and concise code snippets.",
        importance=0.9,
        source="user_explicit",
        confidence=1.0,
        metadata={"scope": "ui_settings"},
        expires_at=datetime.now(UTC) + timedelta(days=365),
    )
    assert mem.memory_id == "mem-001"
    assert mem.category == MemoryCategory.PREFERENCE
    assert mem.importance == 0.9
    assert mem.confidence == 1.0
    assert mem.expires_at is not None

    # Importance validation
    with pytest.raises(ValidationError):
        Memory(memory_id="m2", content="Test", importance=1.5)


# ==========================================
# 7. ConfirmationRequest Model Tests
# ==========================================


def test_confirmation_request_gating():
    """ConfirmationRequest captures high-risk actions with reasons."""
    conf = ConfirmationRequest(
        confirmation_id="conf-email-01",
        task_id="task-email-1",
        step_id="step-send-01",
        action="send_email",
        target="boss@company.com",
        risk_level=RiskLevel.HIGH,
        reason="Sending external email on behalf of user",
        status=ConfirmationStatus.PENDING,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    assert conf.confirmation_id == "conf-email-01"
    assert conf.action == "send_email"
    assert conf.target == "boss@company.com"
    assert conf.risk_level == RiskLevel.HIGH
    assert conf.status == ConfirmationStatus.PENDING
    assert conf.expires_at is not None

    dumped = json.loads(conf.model_dump_json())
    assert dumped["risk_level"] == "HIGH"
    assert dumped["status"] == "PENDING"
