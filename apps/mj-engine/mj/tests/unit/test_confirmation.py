"""Comprehensive unit and scenario tests for the Confirmation Engine (Phase 1 / Step 1.9)."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mj.confirmation import (
    ConfirmationCreateRequest,
    ConfirmationItem,
    ConfirmationService,
    InvalidConfirmationStateError,
    register_confirmation_listener,
    sanitize_arguments,
    unregister_confirmation_listener,
)
from mj.domain.enums import ConfirmationStatus, RiskLevel
from mj.main import create_app
from mj.persistence.database import DatabaseManager


@pytest_asyncio.fixture
async def db_manager():
    """Create isolated in-memory test database."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    try:
        yield manager
    finally:
        await manager.close()


@pytest_asyncio.fixture
async def confirmation_service(db_manager: DatabaseManager):
    """Create ConfirmationService attached to test DB."""
    async with db_manager.session() as session:
        yield ConfirmationService(session)


# ==========================================
# 1. Create Pending Confirmation & Event
# ==========================================


@pytest.mark.asyncio
async def test_create_pending_confirmation(confirmation_service: ConfirmationService):
    """Creating confirmation creates a PENDING record and emits CONFIRMATION_REQUESTED."""
    events_captured = []

    async def listener(event: dict):
        events_captured.append(event)

    register_confirmation_listener(listener)
    try:
        req = ConfirmationCreateRequest(
            tool_name="gmail.send",
            risk_level=RiskLevel.HIGH,
            title="Send Email",
            description="Send email to Rahul with meeting notes",
            target="Rahul <rahul@example.com>",
            arguments={"recipient": "Rahul", "subject": "Project Update"},
            task_id="task_123",
            step_id="step_1",
            expires_in_seconds=300,
        )

        item = await confirmation_service.request_confirmation(req)

        assert item.confirmation_id.startswith("conf_")
        assert item.status == ConfirmationStatus.PENDING
        assert item.tool_name == "gmail.send"
        assert item.risk_level == RiskLevel.HIGH
        assert item.task_id == "task_123"
        assert item.arguments_summary == {"recipient": "Rahul", "subject": "Project Update"}
        assert item.expires_at is not None

        # Verify event was emitted
        assert len(events_captured) == 1
        assert events_captured[0]["type"] == "CONFIRMATION_REQUESTED"
        assert events_captured[0]["confirmation_id"] == item.confirmation_id
    finally:
        unregister_confirmation_listener(listener)


# ==========================================
# 2. Approve Pending Confirmation
# ==========================================


@pytest.mark.asyncio
async def test_approve_pending_confirmation(confirmation_service: ConfirmationService):
    """Approving PENDING confirmation transitions to APPROVED and sets resolution metadata."""
    req = ConfirmationCreateRequest(
        tool_name="system.delete_folder",
        risk_level=RiskLevel.HIGH,
        title="Delete Temp",
        description="Delete temporary folder",
        target="C:\\temp",
    )
    item = await confirmation_service.request_confirmation(req)

    approved_item = await confirmation_service.approve_confirmation(
        item.confirmation_id,
        resolved_by="admin_user",
    )

    assert approved_item.status == ConfirmationStatus.APPROVED
    assert approved_item.resolved_by == "admin_user"
    assert approved_item.resolved_at is not None


# ==========================================
# 3. Reject Pending Confirmation
# ==========================================


@pytest.mark.asyncio
async def test_reject_pending_confirmation(confirmation_service: ConfirmationService):
    """Rejecting PENDING confirmation transitions to REJECTED."""
    req = ConfirmationCreateRequest(
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="unknown@example.com",
    )
    item = await confirmation_service.request_confirmation(req)

    rejected_item = await confirmation_service.reject_confirmation(
        item.confirmation_id,
        resolved_by="user",
        reason="Recipient is incorrect",
    )

    assert rejected_item.status == ConfirmationStatus.REJECTED
    assert rejected_item.resolved_by == "user"
    assert rejected_item.resolved_at is not None


# ==========================================
# 4. Expire Confirmation
# ==========================================


@pytest.mark.asyncio
async def test_expire_confirmation(confirmation_service: ConfirmationService):
    """Expiring confirmation transitions to EXPIRED."""
    req = ConfirmationCreateRequest(
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="test@example.com",
    )
    item = await confirmation_service.request_confirmation(req)

    expired_item = await confirmation_service.expire_confirmation(item.confirmation_id)

    assert expired_item.status == ConfirmationStatus.EXPIRED
    assert expired_item.resolved_by == "system_expiry"


# ==========================================
# 5. Cancel Confirmation
# ==========================================


@pytest.mark.asyncio
async def test_cancel_confirmation(confirmation_service: ConfirmationService):
    """Cancelling confirmation transitions to CANCELLED."""
    req = ConfirmationCreateRequest(
        tool_name="system.reboot",
        risk_level=RiskLevel.HIGH,
        title="Reboot",
        description="Reboot system",
        target="localhost",
    )
    item = await confirmation_service.request_confirmation(req)

    cancelled_item = await confirmation_service.cancel_confirmation(
        item.confirmation_id,
        reason="Task aborted by user",
    )

    assert cancelled_item.status == ConfirmationStatus.CANCELLED
    assert cancelled_item.resolved_by == "system_cancellation"


# ==========================================
# 6. Duplicate Approval Prevention
# ==========================================


@pytest.mark.asyncio
async def test_duplicate_approval_fails(confirmation_service: ConfirmationService):
    """Attempting to approve an already approved confirmation raises InvalidConfirmationStateError."""
    req = ConfirmationCreateRequest(
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="user@example.com",
    )
    item = await confirmation_service.request_confirmation(req)

    # First approval succeeds
    await confirmation_service.approve_confirmation(item.confirmation_id)

    # Second approval fails
    with pytest.raises(InvalidConfirmationStateError):
        await confirmation_service.approve_confirmation(item.confirmation_id)


# ==========================================
# 7. Approve After Reject / Expire / Cancel Fails
# ==========================================


@pytest.mark.asyncio
async def test_approve_after_rejection_fails(confirmation_service: ConfirmationService):
    """Cannot approve after rejection."""
    req = ConfirmationCreateRequest(
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="user@example.com",
    )
    item = await confirmation_service.request_confirmation(req)
    await confirmation_service.reject_confirmation(item.confirmation_id)

    with pytest.raises(InvalidConfirmationStateError):
        await confirmation_service.approve_confirmation(item.confirmation_id)


@pytest.mark.asyncio
async def test_approve_after_expiry_fails(confirmation_service: ConfirmationService):
    """Cannot approve after expiration."""
    req = ConfirmationCreateRequest(
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="user@example.com",
    )
    item = await confirmation_service.request_confirmation(req)
    await confirmation_service.expire_confirmation(item.confirmation_id)

    with pytest.raises(InvalidConfirmationStateError):
        await confirmation_service.approve_confirmation(item.confirmation_id)


@pytest.mark.asyncio
async def test_approve_after_cancellation_fails(confirmation_service: ConfirmationService):
    """Cannot approve after cancellation."""
    req = ConfirmationCreateRequest(
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="user@example.com",
    )
    item = await confirmation_service.request_confirmation(req)
    await confirmation_service.cancel_confirmation(item.confirmation_id)

    with pytest.raises(InvalidConfirmationStateError):
        await confirmation_service.approve_confirmation(item.confirmation_id)


# ==========================================
# 8. Secret Redaction Policy
# ==========================================


def test_secret_redaction_policy():
    """Passwords, API keys, Bearer tokens, and secrets are redacted from arguments."""
    raw_args = {
        "user": "alice",
        "password": "supersecretpassword123",
        "api_key": "sk-12345678901234567890abcdef",
        "auth_header": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.xyz",
        "config": {
            "token": "AIzaSyD-1234567890123456789012345678901",
            "nested_secret": "mj_live_secretkey123456789",
            "safe_param": "regular_value",
        },
        "list_params": ["safe_string", "Bearer secrettoken123456789"],
    }

    sanitized = sanitize_arguments(raw_args)

    assert sanitized["user"] == "alice"
    assert sanitized["password"] == "[REDACTED]"
    assert sanitized["api_key"] == "[REDACTED]"
    assert sanitized["auth_header"] == "[REDACTED]"
    assert sanitized["config"]["token"] == "[REDACTED]"
    assert sanitized["config"]["nested_secret"] == "[REDACTED]"
    assert sanitized["config"]["safe_param"] == "regular_value"
    assert sanitized["list_params"][0] == "safe_string"
    assert "[REDACTED_SECRET]" in sanitized["list_params"][1]


# ==========================================
# 9. API Endpoint Integration
# ==========================================


@pytest.mark.asyncio
async def test_confirmation_api_endpoints(db_manager: DatabaseManager):
    """Test GET /confirmations, POST /approve, POST /reject endpoints."""
    app = create_app()

    # Override get_db_session dependency with isolated db_manager session
    async def override_get_db_session():
        async with db_manager.session() as s:
            yield s

    from mj.persistence.database import get_db_session

    app.dependency_overrides[get_db_session] = override_get_db_session

    transport = ASGITransport(app=app)
    token = app.state.token_manager.token
    async with AsyncClient(transport=transport, base_url="http://test", headers={"X-MJ-Token": token}) as client:
        # Create confirmation directly via service
        async with db_manager.session() as session:
            service = ConfirmationService(session)
            item = await service.request_confirmation(
                ConfirmationCreateRequest(
                    tool_name="gmail.send",
                    risk_level=RiskLevel.HIGH,
                    title="Send Email",
                    description="Send email to client",
                    target="client@corp.com",
                    arguments={"subject": "Invoices"},
                )
            )
            cid = item.confirmation_id

        # 1. GET /confirmations/pending
        res_list = await client.get("/confirmations/pending")
        assert res_list.status_code == 200
        data_list = res_list.json()
        assert len(data_list) >= 1
        assert any(d["confirmation_id"] == cid for d in data_list)

        # 2. GET /confirmations/{cid}
        res_get = await client.get(f"/confirmations/{cid}")
        assert res_get.status_code == 200
        assert res_get.json()["confirmation_id"] == cid
        assert res_get.json()["status"] == "PENDING"

        # 3. POST /confirmations/{cid}/approve
        res_approve = await client.post(f"/confirmations/{cid}/approve", json={"resolved_by": "api_user"})
        assert res_approve.status_code == 200
        assert res_approve.json()["status"] == "APPROVED"
        assert res_approve.json()["resolved_by"] == "api_user"

        # 4. Duplicate approval returns 400
        res_dup = await client.post(f"/confirmations/{cid}/approve")
        assert res_dup.status_code == 400

        # 5. Invalid confirmation ID returns 404
        res_404 = await client.get("/confirmations/non_existent_id")
        assert res_404.status_code == 404


# ==========================================
# 10. Execution Gating Integration Simulation
# ==========================================


@pytest.mark.asyncio
async def test_tool_execution_gating_simulation(confirmation_service: ConfirmationService):
    """Simulate tool execution gating: Tool only executes if confirmation is APPROVED."""
    execution_record = []

    async def execute_sensitive_tool(tool_name: str, args: dict, confirmation: ConfirmationItem) -> str:
        """Gated execution wrapper."""
        if confirmation.status != ConfirmationStatus.APPROVED:
            raise PermissionError(f"Tool '{tool_name}' execution denied. Status: {confirmation.status.value}")
        # Execute tool
        execution_record.append((tool_name, args))
        return f"Successfully executed {tool_name}"

    # Step 1: Request confirmation for high-risk action
    req = ConfirmationCreateRequest(
        tool_name="dummy.high_risk_action",
        risk_level=RiskLevel.HIGH,
        title="Execute High Risk Action",
        description="Run dummy high-risk operation",
        target="test_target",
        arguments={"param1": "val1"},
    )
    item = await confirmation_service.request_confirmation(req)

    # Step 2: Attempting execution while PENDING fails
    with pytest.raises(PermissionError):
        await execute_sensitive_tool(item.tool_name, item.arguments_summary, item)
    assert len(execution_record) == 0

    # Step 3: Approve confirmation
    approved = await confirmation_service.approve_confirmation(item.confirmation_id)

    # Step 4: Execution now succeeds
    result = await execute_sensitive_tool(approved.tool_name, approved.arguments_summary, approved)
    assert result == "Successfully executed dummy.high_risk_action"
    assert len(execution_record) == 1
    assert execution_record[0] == ("dummy.high_risk_action", {"param1": "val1"})
