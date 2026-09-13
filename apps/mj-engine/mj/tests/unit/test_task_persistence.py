"""Unit tests for task persistence, pause/resume, and restart recovery (Phase 6.4/6.5)."""

from typing import Any

import pytest
import pytest_asyncio

from mj.agent import task_store
from mj.agent.loop import AgentLoop
from mj.agent.models import AgentState, AgentStatus
from mj.domain.enums import TaskStatus, TaskStepStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall
from mj.execution.models import ExecutionContext
from mj.persistence.database import DatabaseManager
from mj.persistence.repositories.task_repository import TaskRepository
from mj.security.models import PermissionDecisionType
from mj.verification.models import EvaluationOutcome


@pytest_asyncio.fixture
async def db_manager():
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    yield manager
    await manager.close()


@pytest_asyncio.fixture
async def repo(db_manager: DatabaseManager):
    async with db_manager.session() as session:
        yield TaskRepository(session)


def _task(step_count: int = 2, task_id: str = "task_abc") -> Task:
    steps = [
        TaskStep(
            step_id=f"step_{i + 1}",
            task_id=task_id,
            sequence=i,
            description=f"Execute step {i + 1}",
            tool_call=ToolCall(
                call_id=f"call_{i + 1}",
                tool_name="system.get_volume",
                arguments={},
                task_id=task_id,
                step_id=f"step_{i + 1}",
            ),
        )
        for i in range(step_count)
    ]
    return Task(task_id=task_id, user_request="volume batao aur system health batao", steps=steps)


# ==========================================
# Repository
# ==========================================


@pytest.mark.asyncio
async def test_task_round_trips_through_the_repository(repo: TaskRepository):
    task = _task()

    await repo.upsert(
        task_id=task.task_id,
        session_id=task.session_id,
        user_request=task.user_request,
        status=TaskStatus.RUNNING.value,
        steps_json=[s.model_dump(mode="json") for s in task.steps],
    )
    stored = await repo.get(task.task_id)

    assert stored is not None
    assert stored.status == "RUNNING"
    assert len(stored.steps_json) == 2


@pytest.mark.asyncio
async def test_upsert_overwrites_rather_than_duplicating(repo: TaskRepository):
    task = _task()
    payload = [s.model_dump(mode="json") for s in task.steps]

    await repo.upsert(
        task_id=task.task_id,
        session_id=task.session_id,
        user_request=task.user_request,
        status=TaskStatus.RUNNING.value,
        steps_json=payload,
    )
    await repo.upsert(
        task_id=task.task_id,
        session_id=task.session_id,
        user_request=task.user_request,
        status=TaskStatus.PAUSED.value,
        steps_json=payload,
        summary="Paused by user interrupt.",
    )

    stored = await repo.get(task.task_id)
    assert stored.status == "PAUSED"
    assert stored.summary == "Paused by user interrupt."
    assert len(await repo.list_recent()) == 1


@pytest.mark.asyncio
async def test_interrupted_tasks_are_swept_into_a_resumable_status(repo: TaskRepository):
    """Restart recovery: a row still marked RUNNING belongs to a process that exited."""
    for task_id, status in [("t_run", TaskStatus.RUNNING.value), ("t_done", TaskStatus.COMPLETED.value)]:
        await repo.upsert(
            task_id=task_id,
            session_id="s",
            user_request="x",
            status=status,
            steps_json=[],
        )

    moved = await repo.mark_statuses_bulk(
        from_statuses=[TaskStatus.RUNNING.value, TaskStatus.CREATED.value],
        to_status=TaskStatus.INTERRUPTED.value,
        summary="Interrupted when the engine stopped; can be resumed.",
    )

    assert moved == 1
    assert (await repo.get("t_run")).status == "INTERRUPTED"
    assert (await repo.get("t_done")).status == "COMPLETED"


@pytest.mark.asyncio
async def test_list_by_statuses_filters(repo: TaskRepository):
    await repo.upsert(task_id="a", session_id="s", user_request="x", status="PAUSED", steps_json=[])
    await repo.upsert(task_id="b", session_id="s", user_request="x", status="COMPLETED", steps_json=[])

    paused = await repo.list_by_statuses(["PAUSED", "INTERRUPTED"])

    assert [r.id for r in paused] == ["a"]


# ==========================================
# remaining_steps helper
# ==========================================


def test_remaining_steps_counts_only_unfinished_work():
    task = _task(step_count=3)
    task.steps[0].status = TaskStepStatus.COMPLETED

    assert task_store.remaining_steps(task) == 2


# ==========================================
# AgentLoop pause / resume behaviour
# ==========================================


class _StubOrchestrator:
    def __init__(self) -> None:
        self.executed: list[str] = []

    async def execute_step(self, step: Any, permission_decision: Any, context: Any) -> None:
        self.executed.append(step.step_id)


class _AllowPermissions:
    def evaluate(self, _input: Any) -> Any:
        class _Decision:
            decision = PermissionDecisionType.ALLOW
            reason = "allowed"
            risk_level = None

        return _Decision()


class _PassingVerifier:
    async def verify_step(self, _step: Any) -> Any:
        class _Eval:
            outcome = EvaluationOutcome.SUCCESS
            user_action_required = False
            summary = "ok"

        return _Eval()


def _loop(saved: list[tuple[str, str]] | None = None) -> tuple[AgentLoop, _StubOrchestrator]:
    orchestrator = _StubOrchestrator()

    async def saver(task: Task, status: Any, summary: Any = None, error_message: Any = None) -> bool:
        if saved is not None:
            value = status.value if hasattr(status, "value") else str(status)
            saved.append((task.task_id, value))
        return True

    loop = AgentLoop(
        orchestrator=orchestrator,
        permission_engine=_AllowPermissions(),
        verification_engine=_PassingVerifier(),
        recovery_engine=None,
        task_saver=saver,
    )
    return loop, orchestrator


def _state(cancelled: bool = False) -> AgentState:
    return AgentState(
        agent_run_id="run_1",
        request_id="req_1",
        session_id="s",
        user_request="x",
        status=AgentStatus.EXECUTING,
        cancellation_requested=cancelled,
    )


def _context() -> ExecutionContext:
    return ExecutionContext(request_id="req_1", session_id="s", task_id="task_abc")


@pytest.mark.asyncio
async def test_successful_steps_are_marked_completed():
    """Nothing marked a verified step COMPLETED before, so a resumed task could not
    tell finished steps from pending ones."""
    loop, _ = _loop()
    task = _task(step_count=2)

    result = await loop.run_task(task, _state(), _context())

    assert result.status == AgentStatus.COMPLETED
    assert all(s.status == TaskStepStatus.COMPLETED for s in task.steps)


@pytest.mark.asyncio
async def test_cancellation_saves_the_task_as_paused_and_resumable():
    saved: list[tuple[str, str]] = []
    loop, _ = _loop(saved)
    task = _task(step_count=2)

    result = await loop.run_task(task, _state(cancelled=True), _context())

    assert result.status == AgentStatus.CANCELLED
    assert result.metadata.get("resumable") is True
    assert (task.task_id, TaskStatus.PAUSED.value) in saved


@pytest.mark.asyncio
async def test_resuming_skips_completed_steps():
    loop, orchestrator = _loop()
    task = _task(step_count=3)
    task.steps[0].status = TaskStepStatus.COMPLETED

    result = await loop.run_task(task, _state(), _context())

    assert result.status == AgentStatus.COMPLETED
    # step_1 was already done, so only the remaining two are executed again.
    assert orchestrator.executed == ["step_2", "step_3"]


@pytest.mark.asyncio
async def test_loop_runs_without_a_task_saver():
    """Persistence is optional - the loop must work when nothing is wired to save."""
    orchestrator = _StubOrchestrator()
    loop = AgentLoop(
        orchestrator=orchestrator,
        permission_engine=_AllowPermissions(),
        verification_engine=_PassingVerifier(),
        recovery_engine=None,
    )

    result = await loop.run_task(_task(step_count=1), _state(), _context())

    assert result.status == AgentStatus.COMPLETED


@pytest.mark.asyncio
async def test_a_failing_saver_does_not_break_execution():
    orchestrator = _StubOrchestrator()

    async def broken_saver(*_args: Any, **_kwargs: Any) -> bool:
        raise RuntimeError("database gone")

    loop = AgentLoop(
        orchestrator=orchestrator,
        permission_engine=_AllowPermissions(),
        verification_engine=_PassingVerifier(),
        recovery_engine=None,
        task_saver=broken_saver,
    )

    result = await loop.run_task(_task(step_count=1), _state(), _context())

    assert result.status == AgentStatus.COMPLETED


@pytest.mark.asyncio
async def test_recover_interrupted_tasks_with_zero_steps_marks_failed(db_manager: DatabaseManager):
    """Zero-step protection: tasks interrupted before completing step 1 must be marked FAILED."""
    import mj.persistence.database as database_module

    prev = database_module._db_manager_instance
    database_module._db_manager_instance = db_manager
    try:
        async with db_manager.session() as session:
            await TaskRepository(session).upsert(
                task_id="t_zero",
                session_id="s",
                user_request="test request",
                status=TaskStatus.RUNNING.value,
                steps_json=[{"step_id": "s1", "status": "PENDING"}],
            )

        recovered = await task_store.recover_interrupted_tasks()
        assert recovered >= 1

        async with db_manager.session() as session:
            rec = await TaskRepository(session).get("t_zero")
            assert rec is not None
            assert rec.status == "FAILED"
            assert rec.error_message == "INTERRUPTED_BEFORE_FIRST_STEP"
            assert rec.completed_at is not None
            assert (rec.context_json or {}).get("dismissed") is True
            assert (rec.context_json or {}).get("notifiable") is False
    finally:
        database_module._db_manager_instance = prev


@pytest.mark.asyncio
async def test_recover_interrupted_tasks_reconciles_existing_zero_step_failed_tasks(db_manager: DatabaseManager):
    """Existing 0-step FAILED tasks from previous runs are reconciled with dismissed=True."""
    import mj.persistence.database as database_module

    prev = database_module._db_manager_instance
    database_module._db_manager_instance = db_manager
    try:
        async with db_manager.session() as session:
            await TaskRepository(session).upsert(
                task_id="t_old_zero",
                session_id="s",
                user_request="test stale request",
                status=TaskStatus.FAILED.value,
                steps_json=[],
                summary="Interrupted before completing first step.",
                error_message="INTERRUPTED_BEFORE_FIRST_STEP",
                context_json={},
            )

        recovered = await task_store.recover_interrupted_tasks()
        assert recovered >= 1

        async with db_manager.session() as session:
            rec = await TaskRepository(session).get("t_old_zero")
            assert rec is not None
            assert rec.status == "FAILED"
            assert (rec.context_json or {}).get("dismissed") is True
            assert (rec.context_json or {}).get("notifiable") is False
    finally:
        database_module._db_manager_instance = prev


@pytest.mark.asyncio
async def test_recover_interrupted_tasks_with_completed_steps_marks_interrupted(db_manager: DatabaseManager):
    """Tasks that made real progress (done > 0) are marked INTERRUPTED and resumable."""
    import mj.persistence.database as database_module

    prev = database_module._db_manager_instance
    database_module._db_manager_instance = db_manager
    try:
        async with db_manager.session() as session:
            await TaskRepository(session).upsert(
                task_id="t_progress",
                session_id="s",
                user_request="test multi step",
                status=TaskStatus.RUNNING.value,
                steps_json=[{"step_id": "s1", "status": "COMPLETED"}, {"step_id": "s2", "status": "PENDING"}],
            )

        recovered = await task_store.recover_interrupted_tasks()
        assert recovered >= 1

        async with db_manager.session() as session:
            rec = await TaskRepository(session).get("t_progress")
            assert rec is not None
            assert rec.status == "INTERRUPTED"
    finally:
        database_module._db_manager_instance = prev


@pytest.mark.asyncio
async def test_cancel_and_dismiss_task(db_manager: DatabaseManager):
    """Explicitly cancelling or dismissing marks task CANCELLED and terminal."""
    import mj.persistence.database as database_module

    prev = database_module._db_manager_instance
    database_module._db_manager_instance = db_manager
    try:
        async with db_manager.session() as session:
            await TaskRepository(session).upsert(
                task_id="t_cancel",
                session_id="s",
                user_request="test cancel",
                status=TaskStatus.PAUSED.value,
                steps_json=[],
            )

        cancelled = await task_store.cancel_task("t_cancel", reason="User stopped task.")
        assert cancelled is True

        async with db_manager.session() as session:
            rec = await TaskRepository(session).get("t_cancel")
            assert rec.status == "CANCELLED"
            assert rec.summary == "User stopped task."
            assert rec.completed_at is not None

        dismissed = await task_store.dismiss_task("t_cancel")
        assert dismissed is True
    finally:
        database_module._db_manager_instance = prev


@pytest.mark.asyncio
async def test_reset_task_for_retry(db_manager: DatabaseManager):
    """Resetting a task for retry restores steps to PENDING and status to RUNNING."""
    import mj.persistence.database as database_module

    prev = database_module._db_manager_instance
    database_module._db_manager_instance = db_manager
    try:
        async with db_manager.session() as session:
            await TaskRepository(session).upsert(
                task_id="t_retry",
                session_id="s",
                user_request="test retry",
                status=TaskStatus.FAILED.value,
                steps_json=[
                    {"step_id": "s1", "status": "FAILED", "sequence": 0, "description": "Step 1"},
                ],
            )

        task = await task_store.reset_task_for_retry("t_retry")
        assert task is not None
        assert task.steps[0].status == TaskStepStatus.PENDING

        async with db_manager.session() as session:
            rec = await TaskRepository(session).get("t_retry")
            assert rec.status == "RUNNING"
            assert rec.error_message is None
            assert rec.steps_json[0]["status"] == "PENDING"
    finally:
        database_module._db_manager_instance = prev
