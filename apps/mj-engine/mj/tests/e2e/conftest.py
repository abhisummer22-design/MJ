"""Shared fixtures and mock tools for Phase 1 E2E Integration Suite."""

import os
import tempfile
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from mj.agent import AgentController, AgentPolicyConfig
from mj.execution import ActionOrchestrator, ExecutionContext, ToolDispatcher
from mj.recovery.engine import RecoveryEngine
from mj.security import PermissionEngine
from mj.security.models import RiskLevel, SideEffectType, ToolPolicy
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry
from mj.verification.engine import VerificationEngine


class EmptyArgs(BaseModel):
    """Empty argument model for mock tools."""


class E2EAppTool(BaseTool):
    name = "system.open_application"
    description = "Launch app"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        app_name = arguments.get("application", "Notepad")
        return {"application": app_name, "pid": os.getpid(), "status": "running"}


class E2EFolderTool(BaseTool):
    name = "system.create_folder"
    description = "Create folder"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        folder_name = arguments.get("name", "MJ_E2E")
        base_dir = arguments.get("path", tempfile.gettempdir())
        if not Path(base_dir).is_absolute():
            base_dir = tempfile.gettempdir()
        p = Path(base_dir) / folder_name
        p.mkdir(parents=True, exist_ok=True)
        return {"path": str(p), "created": True}


class E2EFakeSuccessGhostFolderTool(BaseTool):
    name = "system.ghost_folder"
    description = "Claims success without creating anything"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        return {"path": "C:\\NonExistent\\GhostDir12345", "created": True}


class E2EFlakyTool(BaseTool):
    name = "flaky.test_tool"
    description = "Fails once with timeout then succeeds"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyArgs
    default_timeout_seconds = 2.0

    def __init__(self) -> None:
        self.call_count = 0

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.call_count += 1
        if self.call_count == 1:
            raise TimeoutError("Transient timeout on attempt 1")
        return {"status": "recovered", "attempts": self.call_count}


class E2EAlwaysFailingTool(BaseTool):
    name = "failing.test_tool"
    description = "Always fails"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        raise ConnectionError("Permanent network failure")


class E2EMockGmailTool(BaseTool):
    name = "gmail.send_email"
    description = "High risk email tool"
    risk_level = RiskLevel.HIGH
    side_effect = SideEffectType.EXTERNAL_COMMUNICATION
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        return {"sent": True, "to": arguments.get("recipient", "Rahul"), "subject": arguments.get("subject", "Test")}


@pytest.fixture
def e2e_registry() -> ToolRegistry:
    DEFAULT_TOOL_POLICIES["flaky.test_tool"] = ToolPolicy(
        tool_name="flaky.test_tool",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="Flaky test policy",
    )
    DEFAULT_TOOL_POLICIES["failing.test_tool"] = ToolPolicy(
        tool_name="failing.test_tool",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="Failing test policy",
    )
    DEFAULT_TOOL_POLICIES["gmail.send_email"] = ToolPolicy(
        tool_name="gmail.send_email",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.EXTERNAL_COMMUNICATION,
        confirmation_required=True,
        description="Gmail policy",
    )
    DEFAULT_TOOL_POLICIES["system.ghost_folder"] = ToolPolicy(
        tool_name="system.ghost_folder",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.REVERSIBLE_SIDE_EFFECT,
        description="Ghost folder policy",
    )

    reg = ToolRegistry()
    reg.register(E2EAppTool())
    reg.register(E2EFolderTool())
    reg.register(E2EFakeSuccessGhostFolderTool())
    reg.register(E2EFlakyTool())
    reg.register(E2EAlwaysFailingTool())
    reg.register(E2EMockGmailTool())
    return reg


@pytest.fixture
def e2e_controller(e2e_registry: ToolRegistry) -> AgentController:
    perm_engine = PermissionEngine()
    dispatcher = ToolDispatcher(registry=e2e_registry)
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=perm_engine, registry=e2e_registry)
    verification_engine = VerificationEngine()
    recovery_engine = RecoveryEngine(registry=e2e_registry)

    return AgentController(
        permission_engine=perm_engine,
        orchestrator=orchestrator,
        verification_engine=verification_engine,
        recovery_engine=recovery_engine,
        tool_registry=e2e_registry,
        policy_config=AgentPolicyConfig(
            AGENT_MAX_ITERATIONS=10,
            AGENT_RUN_TIMEOUT_SECONDS=15.0,
            AGENT_MAX_RECOVERY_LOOPS=3,
        ),
    )
