"""Every system route that changes something asks the security policy first.

Four routes called their service directly: `POST /system/windows/control`, `POST /system/windows`,
`POST /system/audio/volume` and `POST /system/display/brightness`. `POST /system/files/operations` had
already been fixed the same day, so the bypass was proven by instrumenting `SecurityPolicyEvaluator.evaluate`
with a spy rather than inferred from reading the code: the close route returned 400 from its own body
with `evaluate` never called, while the delete route returned 202 having called it with
`system.file_operations`.

So the load-bearing assertions here are on the spy, not on the status code. A status-only test is passed
by a route that happens to fail for an unrelated reason, which is exactly what happened to the close: it
returned 400 and looked safe while consulting nothing. What has to hold is:

* each of the four routes calls `evaluate`, naming the tool that would really perform the call;
* a `denied_tools` override blocks a call that succeeds today, and the reason reaches the caller;
* a `REQUIRE_CONFIRMATION` is held as a question, not carried out;
* under the default policy nothing changes - the same call is still allowed and still performed.

The spy is a wrapper around the real `evaluate`, not a stub. A stub would only prove the route reads
whatever it is handed; a spy proves the real policy produced the decision the route then acted on, so
`denied_tools={"system.close_window"}` has to be a name the route actually asks about.
"""

from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from mj.agent.task_store import load_task
from mj.confirmation import ConfirmationService
from mj.domain.enums import RiskLevel, TaskStatus
from mj.main import create_app
from mj.persistence.database import DatabaseManager, get_db_session
from mj.security.models import (
    PermissionDecision,
    PermissionEvaluationInput,
    UserSecurityPolicy,
)
from mj.security.policies import SecurityPolicyEvaluator
from mj.tools.system.audio.models import VolumeControlResultData
from mj.tools.system.display.models import BrightnessControlResultData
from mj.tools.system.windows.models import WindowControlResultData

# ==========================================
# Helpers
# ==========================================


@pytest_asyncio.fixture(name="db")
async def database():
    """An in-memory database the confirmation service and the task store both resolve to."""
    import mj.persistence.database as database_module

    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    previous = database_module._db_manager_instance
    database_module._db_manager_instance = manager
    yield manager
    database_module._db_manager_instance = previous
    await manager.close()


@pytest_asyncio.fixture(name="client")
async def api(db: DatabaseManager) -> AsyncIterator[AsyncClient]:
    app = create_app()

    async def session_override():
        async with db.session() as s:
            yield s

    app.dependency_overrides[get_db_session] = session_override
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-MJ-Token": app.state.token_manager.token},
    ) as http:
        yield http


class PolicySpy:
    """Records what each route asked the policy, and can answer with a caller-chosen user policy.

    Wrapping the real method is the point: the decision the route acts on is the one the real evaluator
    produced, so a `denied_tools` override only bites if the route named a tool the override covers.
    """

    def __init__(self, real: Callable[..., PermissionDecision]) -> None:
        self._real = real
        self._evaluator = SecurityPolicyEvaluator()
        self.calls: list[PermissionEvaluationInput] = []
        self.policy: UserSecurityPolicy | None = None

    def __call__(self, input_data: PermissionEvaluationInput) -> PermissionDecision:
        self.calls.append(input_data)
        if self.policy is not None:
            input_data = input_data.model_copy(update={"user_policy": self.policy})
        return self._real(self._evaluator, input_data)

    @property
    def tool_names(self) -> list[str | None]:
        return [call.tool_name for call in self.calls]


@pytest.fixture(name="spy")
def policy_spy(monkeypatch: pytest.MonkeyPatch) -> PolicySpy:
    spy = PolicySpy(SecurityPolicyEvaluator.evaluate)
    monkeypatch.setattr(SecurityPolicyEvaluator, "evaluate", spy)
    return spy


@pytest.fixture(name="executed")
def recorded_service_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every service call these routes would have made, so "nothing happened" is assertable.

    Real window, audio and display services would act on this machine - closing a window, changing the
    volume - so they are replaced outright rather than allowed to run.
    """
    calls: list[str] = []

    def recording(name: str, result: BaseModel) -> Callable[..., Any]:
        async def execute_action(**kwargs: Any) -> BaseModel:
            calls.append(name)
            return result

        return execute_action

    monkeypatch.setattr(
        "mj.api.routes.system._windows_service.execute_action",
        recording(
            "windows",
            WindowControlResultData(action="close", status="COMPLETED", verified=True, message="closed"),
        ),
    )
    monkeypatch.setattr(
        "mj.api.routes.system._audio_service.execute_action",
        recording(
            "volume",
            VolumeControlResultData(action="set", volume=40, muted=False, status="COMPLETED", verified=True),
        ),
    )
    monkeypatch.setattr(
        "mj.api.routes.system._display_service.execute_action",
        recording(
            "brightness",
            BrightnessControlResultData(action="set", brightness=60, status="COMPLETED", verified=True),
        ),
    )
    return calls


WINDOW_CLOSE = {"action": "close", "target": "Notepad"}
WINDOW_ALIAS_CLOSE = {"action": "close", "target": "Notepad"}
VOLUME_SET = {"action": "set", "value": 40}
BRIGHTNESS_SET = {"action": "set", "value": 60}

MUTATING_ROUTES: list[tuple[str, str, dict[str, Any], str, str]] = [
    ("/system/windows/control", "windows", WINDOW_CLOSE, "system.close_window", "close"),
    ("/system/windows", "windows", WINDOW_ALIAS_CLOSE, "system.close_window", "close"),
    ("/system/audio/volume", "volume", VOLUME_SET, "system.set_volume", "volume"),
    ("/system/display/brightness", "brightness", BRIGHTNESS_SET, "system.set_brightness", "brightness"),
]
"""`(path, service, body, tool the policy must be asked about, which service must have been called)`.

The tool name is the load-bearing part. `denied_tools` is matched on exactly this string, so a route that
asked about the umbrella `system.window_control` instead would report ALLOW for exactly the call a user
meant to block - which is the bug, restated.
"""

ROUTE_IDS = [f"{path}-{index}" for index, (path, *_rest) in enumerate(MUTATING_ROUTES)]


async def ask(client: AsyncClient, path: str, body: dict[str, Any]):
    return await client.post(path, json=body)


# ==========================================
# The route asks at all
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "service", "body", "tool_name", "_service"), MUTATING_ROUTES, ids=ROUTE_IDS)
async def test_a_mutating_route_asks_the_policy_before_it_acts(
    client: AsyncClient, spy: PolicySpy, executed: list[str], path: str, service: str, body: dict[str, Any], tool_name: str, _service: str
):
    """`evaluate` is called, and the answer is acted on.

    Both halves matter. The spy proves the policy was consulted; the service call proves the route still
    does the work when the policy allows it, which is what stops this from being fixed by refusing
    everything.
    """
    spy.calls.clear()

    response = await ask(client, path, body)

    assert spy.tool_names, f"{path} performed the work without asking the policy anything"
    assert spy.calls[0].tool_name == tool_name, f"{path} asked about the wrong tool, so a denial of {tool_name} cannot reach it"
    assert response.status_code == 200, response.text
    assert executed == [service], f"{path} was allowed by policy but did not perform the work"


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "service", "body", "tool_name", "_service"), MUTATING_ROUTES, ids=ROUTE_IDS)
async def test_a_tool_the_user_denied_is_not_performed_over_http(
    client: AsyncClient, spy: PolicySpy, executed: list[str], path: str, body: dict[str, Any], tool_name: str, service: str, _service: str
):
    """`denied_tools={tool}` blocks a call that is allowed today, and says why.

    The policy is the real one, so this only denies because the route named the tool the override names.
    Asserted on the spy as well as the status, because a route that called no policy could answer 403 for
    some other reason and pass a status-only version of this test.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy(denied_tools={tool_name})

    response = await ask(client, path, body)

    assert spy.tool_names == [tool_name], f"{path} never asked about {tool_name}, so this denial proves nothing"
    assert response.status_code == 403, response.text
    detail = response.json()["error"]["message"]
    assert tool_name in detail and "denied by user security policy" in detail, (
        f"the caller cannot learn that their own policy blocked this: {detail!r}"
    )
    assert executed == [], f"{path} performed a call the user's policy had denied"


@pytest.mark.asyncio
async def test_a_denial_of_close_does_not_block_the_other_window_actions(
    client: AsyncClient, spy: PolicySpy, executed: list[str]
):
    """The override names one tool. A minimize is still a minimize.

    Without this, "route every call through the evaluator" could be satisfied by asking about a name that
    is denied or unrecognised for everything, which would block the user's own work rather than their
    denied work.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy(denied_tools={"system.close_window"})

    denied = await ask(client, "/system/windows/control", WINDOW_CLOSE)
    allowed = await ask(client, "/system/windows/control", {"action": "minimize", "target": "Notepad"})

    assert denied.status_code == 403
    assert allowed.status_code == 200, allowed.text
    assert spy.tool_names == ["system.close_window", "system.minimize_window"]
    assert executed == ["windows"], "a denied close was performed, or an allowed minimize was not"


@pytest.mark.asyncio
async def test_a_tool_the_registry_does_not_know_is_still_refused(
    client: AsyncClient, spy: PolicySpy, executed: list[str], monkeypatch: pytest.MonkeyPatch
):
    """Asking under a name the registry has never heard of must not become a way through.

    `SecurityPolicyEvaluator` refuses an unrecognised tool outright rather than defaulting to allow, and
    that refusal is the reason the tool names in this module are the registered ones and not descriptive
    ones of their own.
    """
    spy.calls.clear()
    monkeypatch.setattr("mj.api.routes.system._tool_for_volume_action", lambda action: "system.mute_everything")

    response = await ask(client, "/system/audio/volume", VOLUME_SET)

    assert spy.tool_names == ["system.mute_everything"]
    assert response.status_code == 403, response.text
    assert executed == []


# ==========================================
# Confirming instead of performing
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "service", "body", "tool_name", "_service"), MUTATING_ROUTES, ids=ROUTE_IDS)
async def test_a_call_the_policy_wants_confirmed_is_held_not_performed(
    client: AsyncClient,
    db: DatabaseManager,
    spy: PolicySpy,
    executed: list[str],
    path: str,
    body: dict[str, Any],
    tool_name: str,
    service: str,
    _service: str,
):
    """`REQUIRE_CONFIRMATION` becomes a question with a real confirmation behind it.

    `always_confirm_high_risk` is on by default, so raising this tool's risk is enough to ask the user -
    no other part of the policy is bent. The question is the only thing this produces: nothing on the
    machine changes, and the confirmation shows up in the pending list the app reads on connect, so it is
    one a person can actually answer.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy(custom_risk_overrides={tool_name: RiskLevel.HIGH})

    response = await ask(client, path, body)

    assert spy.tool_names == [tool_name]
    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["status"] == "AWAITING_CONFIRMATION"
    assert payload["operation"] == body["action"]
    assert payload["confirmation_id"]
    assert executed == [], f"{path} carried out a call the policy said to confirm first"

    async with db.session() as session:
        item = await ConfirmationService(session).get_confirmation(payload["confirmation_id"])
    assert item is not None, "the 202 promised an approval that was never recorded"
    assert item.tool_name == tool_name, "the question does not name the tool the approval would authorise"
    assert item.arguments_summary["action"] == body["action"]
    assert (await client.get("/confirmations/pending")).json()[0]["confirmation_id"] == payload["confirmation_id"]


@pytest.mark.asyncio
async def test_the_held_call_is_the_one_that_was_asked_for(
    client: AsyncClient, db: DatabaseManager, spy: PolicySpy, executed: list[str]
):
    """The stored step holds this call and nothing else, so an approval could only run this call.

    Asserted rather than taken on trust from `http_gate`, because that helper's whole argument is that the
    task behind the confirmation is the missing half of the agent path.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy(custom_risk_overrides={"system.close_window": RiskLevel.HIGH})

    response = await ask(client, "/system/windows/control", WINDOW_CLOSE)

    held, status = await load_task_for(db, response.json()["confirmation_id"])
    assert status == TaskStatus.AWAITING_CONFIRMATION.value
    assert held.steps[0].tool_call is not None
    assert held.steps[0].tool_call.tool_name == "system.close_window"
    assert held.steps[0].tool_call.arguments["action"] == "close"
    assert held.steps[0].tool_call.arguments["target"] == "Notepad"
    assert executed == []


@pytest.mark.asyncio
async def test_a_confirmation_nobody_can_record_is_not_promised(
    client: AsyncClient, spy: PolicySpy, executed: list[str], monkeypatch: pytest.MonkeyPatch
):
    """If the question cannot be written down, the call is refused rather than reported as pending.

    A 202 here would promise an approval nothing could honour, which is the original bypass in a quieter
    voice: the caller believes the work is queued and nothing ever happens.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy(custom_risk_overrides={"system.close_window": RiskLevel.HIGH})

    async def no_task_store(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr("mj.agent.task_store.save_task", no_task_store)

    response = await ask(client, "/system/windows/control", WINDOW_CLOSE)

    assert response.status_code == 503, response.text
    assert executed == [], "the call was carried out although the question could not be raised"
    assert (await client.get("/confirmations/pending")).json() == []


async def load_task_for(db: DatabaseManager, confirmation_id: str):
    """The stored task a confirmation is bound to, and its status: `(task, status)`."""
    async with db.session() as session:
        item = await ConfirmationService(session).get_confirmation(confirmation_id)
    assert item is not None and item.task_id is not None
    task, status = await load_task(item.task_id)
    assert task is not None, "the confirmation has no task behind it, so approving it could never run anything"
    return task, status


# ==========================================
# What did not change
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "service", "body", "_tool_name", "_service"), MUTATING_ROUTES, ids=ROUTE_IDS)
async def test_the_default_policy_still_allows_these_calls(
    client: AsyncClient, spy: PolicySpy, executed: list[str], path: str, body: dict[str, Any], service: str, _tool_name: str, _service: str
):
    """Adding the gate must not cost the caller the capability.

    Every tool named above is LOW or MEDIUM with no confirmation of its own, so the default policy allows
    all four. A fix that made them ask, or refuse them, would be a different bug traded for this one.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy()

    response = await ask(client, path, body)

    assert spy.tool_names, f"{path} is no longer consulting the policy at all"
    assert response.status_code == 200, response.text
    assert executed == [service]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "body", "service"),
    [
        ("/system/windows/control", {"action": "list"}, "windows"),
        ("/system/windows/control", {"action": "move", "target": "Notepad", "x": 10, "y": 20}, "windows"),
        ("/system/windows", {"action": "resize", "target": "Notepad", "width": 800, "height": 600}, "windows"),
        ("/system/audio/volume", {"action": "get"}, "volume"),
        ("/system/display/brightness", {"action": "get"}, "brightness"),
    ],
)
async def test_the_reads_and_the_actions_without_a_tool_of_their_own_still_work(
    client: AsyncClient, spy: PolicySpy, executed: list[str], path: str, body: dict[str, Any], service: str
):
    """`move` and `resize` have no registered tool that fixes their action, so they are asked about under
    the route's own tool - which the registry does know, and which asks for no confirmation. A name of our
    own invention would be refused by `unknown_tool_protection`, taking the capability away.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy()

    response = await ask(client, path, body)

    assert response.status_code == 200, response.text
    assert len(spy.calls) == 1, f"{path} asked the policy {len(spy.calls)} times for one call"
    assert executed == [service]


@pytest.mark.asyncio
async def test_the_window_alias_route_and_the_current_one_ask_under_the_same_action_tools(
    client: AsyncClient, spy: PolicySpy, executed: list[str]
):
    """`POST /system/windows` is the backward-compatible alias and reached the same service.

    It is the reason the denial test above covers both paths: with one of them left unguarded, a caller
    denied a close would simply have used the other URL.
    """
    spy.calls.clear()
    spy.policy = UserSecurityPolicy(denied_tools={"system.close_window"})

    for path in ("/system/windows/control", "/system/windows"):
        assert (await ask(client, path, WINDOW_CLOSE)).status_code == 403, path

    assert spy.tool_names == ["system.close_window", "system.close_window"]
    assert executed == []


@pytest.mark.asyncio
async def test_a_rejected_confirmation_leaves_the_machine_alone(client: AsyncClient, spy: PolicySpy, executed: list[str]):
    """Declining the question is one of the ways of answering "no", and it changes nothing."""
    spy.calls.clear()
    spy.policy = UserSecurityPolicy(custom_risk_overrides={"system.close_window": RiskLevel.HIGH})

    held = await ask(client, "/system/windows/control", WINDOW_CLOSE)
    reject = await client.post(f"/confirmations/{held.json()['confirmation_id']}/reject", json={"reason": "not now"})

    assert reject.status_code == 200 and reject.json()["status"] == "REJECTED"
    assert executed == []
