"""What happens after the user answers a confirmation.

Approving a confirmation used to only mark its row APPROVED. Nothing listened for that, so an action that asked
first (a delete, say) could be requested and approved and then never happen, with the task waiting for ever.
These tests run the real AgentLoop, permission engine, orchestrator and task store against mock tools and an
in-memory database: an approved action runs once and is reported in the chat, a declined one is dropped, and
an approval is only honoured for exactly the action that was asked about.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from mj.agent import AgentController, AgentPolicyConfig, AgentResult, AgentState, AgentStatus
from mj.agent.planner import PlannedStep
from mj.agent.task_store import cancel_task, load_task, save_task
from mj.confirmation import ConfirmationService
from mj.confirmation.models import ConfirmationItem
from mj.domain.enums import ConfirmationStatus, RiskLevel, TaskStatus
from mj.execution import ExecutionContext, register_execution_listener, unregister_execution_listener
from mj.main import create_app
from mj.persistence.database import DatabaseManager
from mj.persistence.service import PersistenceService
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry

SESSION = "confirm-session"


class SourceArgs(BaseModel):
    source: str


class OpenArgs(BaseModel):
    query: str | None = None


class MockTool(BaseTool):
    def __init__(self, name: str, schema: type[BaseModel], risk: RiskLevel, result: Any) -> None:
        self.name = name
        self.description = f"mock {name}"
        self.args_schema = schema
        self.risk_level = risk
        self.side_effect = SideEffectType.NO_SIDE_EFFECT
        self.result = result  # a dict, or a function of the arguments
        self.executed: list[dict[str, Any]] = []

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.executed.append(arguments)
        return self.result(arguments) if callable(self.result) else self.result


def deleted(arguments: dict[str, Any]) -> dict[str, Any]:
    """What the real delete tool reports, which the file-operation verification checks against the disk."""
    return {"operation": "delete", "source": arguments["source"], "status": "COMPLETED"}


class FlakyDelete(MockTool):
    """Reports success on the first call but leaves the file, so verification fails; the second call really deletes it."""

    def __init__(self) -> None:
        super().__init__("system.delete_file", SourceArgs, RiskLevel.HIGH, deleted)

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.executed.append(arguments)
        if len(self.executed) >= 2:
            Path(arguments["source"]).unlink(missing_ok=True)
        return deleted(arguments)


@pytest_asyncio.fixture(name="db")
async def database():
    """An in-memory database that the loop's and task store's own get_db_manager() lookups resolve to."""
    import mj.persistence.database as database_module

    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    previous = database_module._db_manager_instance
    database_module._db_manager_instance = manager
    yield manager
    database_module._db_manager_instance = previous
    await manager.close()


class Rig:
    """A real controller over mock tools, and everything that happened to it."""

    def __init__(self, db: DatabaseManager, delete: MockTool | None = None, extra_tools: tuple[BaseTool, ...] = ()) -> None:
        self.db = db
        self.delete = delete or MockTool("system.delete_file", SourceArgs, RiskLevel.HIGH, deleted)
        self.open = MockTool("system.open_application", OpenArgs, RiskLevel.LOW, {"application": "Notepad", "pid": os.getpid()})
        registry = ToolRegistry()
        registry.register(self.delete)
        registry.register(self.open)
        for tool in extra_tools:
            registry.register(tool)
        self.controller = AgentController(
            tool_registry=registry,
            policy_config=AgentPolicyConfig(AGENT_MAX_ITERATIONS=6, AGENT_RUN_TIMEOUT_SECONDS=10.0, AGENT_MAX_RECOVERY_LOOPS=2),
        )
        self.events: list[dict[str, Any]] = []
        self.conversation_id = ""

    async def __aenter__(self) -> Self:
        async def listener(event: dict[str, Any]) -> None:
            self.events.append(event)

        self._listener = listener
        register_execution_listener(listener)
        async with self.db.session() as session:
            conversation = await PersistenceService(session).resolve_active_conversation(session_id=SESSION)
            self.conversation_id = conversation.id
        return self

    async def __aexit__(self, *exc: object) -> None:
        unregister_execution_listener(self._listener)

    async def ask(self, steps: list[PlannedStep], text: str = "delete report.txt") -> tuple[Any, AgentResult]:
        """Run a task through the real loop, as a chat turn would; it stops if a step needs confirmation."""
        task = self.controller._build_task(steps, user_input=text, session_id=SESSION, conversation_id=self.conversation_id)
        state = AgentState(agent_run_id="run", request_id="req", session_id=SESSION, task_id=task.task_id, user_request=text)
        context = ExecutionContext(request_id="req", session_id=SESSION, conversation_id=self.conversation_id, task_id=task.task_id)
        result = await self.controller.loop.run_task(task, state, context)
        return task, result

    async def pending(self, result: AgentResult) -> ConfirmationItem:
        async with self.db.session() as session:
            item = await ConfirmationService(session).get_confirmation(result.metadata["confirmation_id"])
        assert item is not None
        return item

    async def approve(self, item: ConfirmationItem) -> ConfirmationItem:
        async with self.db.session() as session:
            return await ConfirmationService(session).approve_confirmation(item.confirmation_id)

    async def reject(self, item: ConfirmationItem) -> ConfirmationItem:
        async with self.db.session() as session:
            return await ConfirmationService(session).reject_confirmation(item.confirmation_id)

    async def messages(self) -> list[Any]:
        async with self.db.session() as session:
            return await PersistenceService(session).get_recent_conversation_history(self.conversation_id, limit=20)

    def types(self) -> list[str]:
        return [str(event.get("type")) for event in self.events]

    def said(self) -> str:
        return " ".join(str(event["content"]) for event in self.events if event.get("type") == "TEXT_DELTA")


def delete_step(source: str = "C:/Users/me/Documents/report.txt") -> PlannedStep:
    return PlannedStep(description=f"delete file (source={source})", tool_name="system.delete_file", arguments={"source": source})


def open_step() -> PlannedStep:
    return PlannedStep(description="open application (query=notepad)", tool_name="system.open_application", arguments={"query": "notepad"})


# ==========================================
# Before the answer
# ==========================================


@pytest.mark.asyncio
async def test_a_step_that_needs_confirmation_waits_and_the_task_is_recorded_as_waiting(db: DatabaseManager):
    async with Rig(db) as rig:
        task, result = await rig.ask([delete_step()])

        assert result.status == AgentStatus.WAITING_CONFIRMATION
        assert rig.delete.executed == []
        stored = await load_task(task.task_id)
        assert stored is not None and stored[1] == TaskStatus.AWAITING_CONFIRMATION.value


@pytest.mark.asyncio
async def test_a_waiting_task_is_not_swept_up_as_interrupted_at_the_next_startup(db: DatabaseManager):
    """It used to stay RUNNING, which a restart turns into FAILED for a task that had done nothing yet."""
    from mj.agent.task_store import recover_interrupted_tasks

    async with Rig(db) as rig:
        task, _ = await rig.ask([delete_step()])

        await recover_interrupted_tasks()

        stored = await load_task(task.task_id)
        assert stored is not None and stored[1] == TaskStatus.AWAITING_CONFIRMATION.value


# ==========================================
# Approved
# ==========================================


@pytest.mark.asyncio
async def test_approving_runs_the_action_once_and_says_so_in_the_chat(db: DatabaseManager):
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        item = await rig.approve(await rig.pending(waiting))

        result = await rig.controller.settle_confirmation(item)

        assert result is not None and result.status == AgentStatus.COMPLETED
        assert rig.delete.executed == [{"source": "C:/Users/me/Documents/report.txt"}]
        stored = await load_task(task.task_id)
        assert stored is not None and stored[1] == TaskStatus.COMPLETED.value
        # On screen, as any other reply.
        types = rig.types()
        assert types.index("AGENT_RESUMED") < types.index("AGENT_STEP_COMPLETED") < types.index("RESPONSE_START")
        assert types.index("RESPONSE_START") < types.index("TEXT_DELTA") < types.index("RESPONSE_COMPLETE")
        assert "delete file" in rig.said()
        # And in the saved conversation, marked as an action's reply so later turns are not taught to imitate it.
        saved = [m for m in await rig.messages() if m.role == "assistant"]
        assert len(saved) == 1
        assert saved[0].metadata_json["actions"] == ["delete file (source=C:/Users/me/Documents/report.txt)"]


@pytest.mark.asyncio
async def test_only_the_step_that_was_waiting_runs_when_earlier_ones_already_did(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([open_step(), delete_step()], text="open notepad and delete report.txt")
        assert len(rig.open.executed) == 1 and rig.delete.executed == []
        item = await rig.approve(await rig.pending(waiting))

        result = await rig.controller.settle_confirmation(item)

        assert result is not None and result.status == AgentStatus.COMPLETED
        assert len(rig.open.executed) == 1  # not opened a second time
        assert len(rig.delete.executed) == 1


@pytest.mark.asyncio
async def test_answering_twice_at_once_still_runs_it_once(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.approve(await rig.pending(waiting))

        await asyncio.gather(rig.controller.settle_confirmation(item), rig.controller.settle_confirmation(item))

        assert len(rig.delete.executed) == 1


@pytest.mark.asyncio
async def test_a_retry_after_an_approved_run_does_not_ask_the_user_again(db: DatabaseManager, tmp_path: Path):
    """Verification failed after the approved delete, so recovery retries it. That retry is the same approved
    action, so it must not stop at another confirmation (it used to: the task ended as failed)."""
    target = tmp_path / "report.txt"
    target.write_text("data")
    flaky = FlakyDelete()
    async with Rig(db, delete=flaky) as rig:
        _, waiting = await rig.ask([delete_step(str(target))])
        item = await rig.approve(await rig.pending(waiting))

        result = await rig.controller.settle_confirmation(item)

        assert result is not None and result.status == AgentStatus.COMPLETED, result
        assert len(flaky.executed) == 2 and not target.exists()
        assert "CONFIRMATION_REQUIRED" not in rig.types()[rig.types().index("AGENT_RESUMED"):]


@pytest.mark.asyncio
async def test_settling_again_after_it_ran_does_nothing(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.approve(await rig.pending(waiting))
        await rig.controller.settle_confirmation(item)

        assert await rig.controller.settle_confirmation(item) is None

        assert len(rig.delete.executed) == 1


@pytest.mark.asyncio
async def test_an_approval_is_not_good_for_a_changed_action(db: DatabaseManager):
    """The approval names a source. If the stored step no longer says that, it is not the action that was approved."""
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step("C:/Users/me/Documents/report.txt")])
        item = await rig.approve(await rig.pending(waiting))
        loaded = await load_task(task.task_id)
        assert loaded is not None
        swapped, _ = loaded
        assert swapped.steps[0].tool_call is not None
        swapped.steps[0].tool_call.arguments["source"] = "C:/Users/me/Documents/important.docx"
        await save_task(swapped, TaskStatus.AWAITING_CONFIRMATION)

        result = await rig.controller.settle_confirmation(item)

        assert result is not None and result.status == AgentStatus.ABORTED
        assert rig.delete.executed == []


@pytest.mark.asyncio
async def test_an_expired_approval_is_refused(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.approve(await rig.pending(waiting))
        stale = item.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)})

        result = await rig.controller.settle_confirmation(stale)

        assert result is not None and result.status == AgentStatus.ABORTED
        assert rig.delete.executed == []


@pytest.mark.asyncio
async def test_an_approval_that_was_never_recorded_as_approved_does_nothing(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        still_pending = await rig.pending(waiting)

        assert await rig.controller.settle_confirmation(still_pending) is None

        assert rig.delete.executed == []


@pytest.mark.asyncio
async def test_a_task_cancelled_while_the_question_was_open_is_not_run_and_the_user_is_told(db: DatabaseManager):
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        item = await rig.approve(await rig.pending(waiting))
        await cancel_task(task.task_id)

        result = await rig.controller.settle_confirmation(item)

        assert result is None
        assert rig.delete.executed == []
        assert "cancelled" in rig.said()


@pytest.mark.asyncio
async def test_a_confirmation_with_no_task_behind_it_is_a_quiet_no_op(db: DatabaseManager):
    async with Rig(db) as rig:
        async with db.session() as session:
            from mj.confirmation import ConfirmationCreateRequest

            service = ConfirmationService(session)
            created = await service.request_confirmation(
                ConfirmationCreateRequest(tool_name="gmail.send", title="Send", description="Send", target="a@b.c")
            )
            approved = await service.approve_confirmation(created.confirmation_id)
        rig.events.clear()

        assert await rig.controller.settle_confirmation(approved) is None
        assert rig.events == []


@pytest.mark.asyncio
async def test_an_approval_for_a_task_that_is_not_stored_is_a_quiet_no_op(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.approve(await rig.pending(waiting))
        gone = item.model_copy(update={"task_id": "task_that_never_was"})

        assert await rig.controller.settle_confirmation(gone) is None
        assert rig.delete.executed == []


@pytest.mark.asyncio
async def test_a_run_that_takes_too_long_is_a_reported_failure(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.approve(await rig.pending(waiting))

        async def slow(*args: Any, **kwargs: Any) -> AgentResult:
            await asyncio.sleep(5)
            raise AssertionError("should have timed out")

        rig.controller.loop.run_task = slow  # type: ignore[method-assign]
        rig.controller.confirmations._config = AgentPolicyConfig.model_construct(AGENT_RUN_TIMEOUT_SECONDS=0.2)

        result = await rig.controller.settle_confirmation(item)

        assert result is not None and result.status == AgentStatus.FAILED and result.error == "AGENT_TIMEOUT"
        assert "AGENT_FAILED" in rig.types() and "TEXT_DELTA" in rig.types()


# ==========================================
# A later step asks its own question
# ==========================================


@pytest.mark.asyncio
async def test_when_the_next_step_asks_too_the_user_answers_that_instead_of_being_told_it_is_done(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step("C:/a/one.txt"), delete_step("C:/a/two.txt")], text="delete one.txt and two.txt")
        first = await rig.approve(await rig.pending(waiting))

        result = await rig.controller.settle_confirmation(first)

        assert result is not None and result.status == AgentStatus.WAITING_CONFIRMATION
        assert rig.delete.executed == [{"source": "C:/a/one.txt"}]
        assert "TEXT_DELTA" not in rig.types()  # no "done" message: there is a second question to answer
        second = await rig.approve(await rig.pending(result))
        finished = await rig.controller.settle_confirmation(second)
        assert finished is not None and finished.status == AgentStatus.COMPLETED
        assert [e["source"] for e in rig.delete.executed] == ["C:/a/one.txt", "C:/a/two.txt"]


# ==========================================
# Declined
# ==========================================


@pytest.mark.asyncio
async def test_declining_cancels_the_task_and_says_nothing_was_done(db: DatabaseManager):
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        item = await rig.reject(await rig.pending(waiting))

        result = await rig.controller.settle_confirmation(item)

        assert result is None
        assert rig.delete.executed == []
        stored = await load_task(task.task_id)
        assert stored is not None and stored[1] == TaskStatus.CANCELLED.value
        assert "declined" in rig.said() and "not done" in rig.said()
        types = rig.types()
        assert types.index("RESPONSE_START") < types.index("TEXT_DELTA") < types.index("RESPONSE_COMPLETE")


# ==========================================
# Through the API
# ==========================================


@pytest.mark.asyncio
async def test_the_approve_endpoint_returns_at_once_and_the_action_then_runs(db: DatabaseManager, monkeypatch: pytest.MonkeyPatch):
    async with Rig(db) as rig:
        monkeypatch.setattr("mj.agent.controller._default_agent_controller", rig.controller)
        _, waiting = await rig.ask([delete_step()])
        confirmation_id = waiting.metadata["confirmation_id"]

        app = create_app()

        async def session_override():
            async with db.session() as s:
                yield s

        from mj.persistence.database import get_db_session

        app.dependency_overrides[get_db_session] = session_override
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers={"X-MJ-Token": app.state.token_manager.token}
        ) as client:
            response = await client.post(f"/confirmations/{confirmation_id}/approve", json={"resolved_by": "test"})
            assert response.status_code == 200 and response.json()["status"] == "APPROVED"
            await asyncio.gather(*rig.controller.confirmations._jobs)

        assert len(rig.delete.executed) == 1
        assert "RESPONSE_COMPLETE" in rig.types()


@pytest.mark.asyncio
async def test_the_reject_endpoint_drops_the_task(db: DatabaseManager, monkeypatch: pytest.MonkeyPatch):
    async with Rig(db) as rig:
        monkeypatch.setattr("mj.agent.controller._default_agent_controller", rig.controller)
        task, waiting = await rig.ask([delete_step()])
        confirmation_id = waiting.metadata["confirmation_id"]

        app = create_app()

        async def session_override():
            async with db.session() as s:
                yield s

        from mj.persistence.database import get_db_session

        app.dependency_overrides[get_db_session] = session_override
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers={"X-MJ-Token": app.state.token_manager.token}
        ) as client:
            response = await client.post(f"/confirmations/{confirmation_id}/reject", json={"reason": "no"})
            assert response.status_code == 200 and response.json()["status"] == "REJECTED"
            await asyncio.gather(*rig.controller.confirmations._jobs)

        assert rig.delete.executed == []
        stored = await load_task(task.task_id)
        assert stored is not None and stored[1] == TaskStatus.CANCELLED.value


@pytest.mark.asyncio
async def test_a_failure_to_act_on_the_answer_does_not_fail_the_request(db: DatabaseManager, monkeypatch: pytest.MonkeyPatch):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        confirmation_id = waiting.metadata["confirmation_id"]

        def broken() -> Any:
            raise RuntimeError("the agent could not be built")

        monkeypatch.setattr("mj.agent.controller.get_default_agent_controller", broken)
        app = create_app()

        async def session_override():
            async with db.session() as s:
                yield s

        from mj.persistence.database import get_db_session

        app.dependency_overrides[get_db_session] = session_override
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers={"X-MJ-Token": app.state.token_manager.token}
        ) as client:
            response = await client.post(f"/confirmations/{confirmation_id}/approve")

        assert response.status_code == 200 and response.json()["status"] == "APPROVED"


def test_the_status_a_waiting_task_is_saved_with_exists():
    assert TaskStatus.AWAITING_CONFIRMATION.value == "AWAITING_CONFIRMATION"
    assert ConfirmationStatus.APPROVED.value == "APPROVED"
