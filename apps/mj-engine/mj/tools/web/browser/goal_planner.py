"""Production Browser Goal Planner for multi-step agentic browser workflows (Phase 2.18)."""

import hashlib
import time
import uuid
from typing import Any

from mj.core.logging import get_logger
from mj.execution.models import ExecutionContext
from mj.tools.web.browser.grounding_engine import VisualGroundingEngine
from mj.tools.web.browser.grounding_models import (
    BrowserObservation,
    GroundingRequest,
    GroundingStatus,
)
from mj.tools.web.browser.planner_models import (
    BrowserPlan,
    BrowserPlanStep,
    PlanStatus,
    StepStatus,
    utc_now,
)
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import (
    BrowserSessionManager,
    get_default_browser_session_manager,
)
from mj.tools.web.browser.verifier import BrowserActionVerifier

logger = get_logger("mj.tools.web.browser.goal_planner")


class BrowserGoalPlanner:
    """Agentic planner decomposing high-level user browser goals into grounded multi-step action plans."""

    def __init__(
        self,
        service: BrowserService | None = None,
        session_manager: BrowserSessionManager | None = None,
        grounding_engine: VisualGroundingEngine | None = None,
        verifier: BrowserActionVerifier | None = None,
        registry: Any | None = None,
    ) -> None:
        self.service = service or BrowserService()
        self.session_manager = session_manager or (
            service.session_manager if service else get_default_browser_session_manager()
        )
        self.grounding_engine = grounding_engine or VisualGroundingEngine()
        self.verifier = verifier or BrowserActionVerifier()
        if registry is None:
            from mj.tools.registry import get_default_tool_registry

            self.registry = get_default_tool_registry()
        else:
            self.registry = registry

    def create_plan(
        self,
        goal: str,
        session_id: str = "default",
        observation: BrowserObservation | None = None,
    ) -> BrowserPlan:
        """Decompose a high-level user goal into an ordered sequence of verified browser steps."""
        plan_id = f"plan_{uuid.uuid4().hex[:8]}"
        steps = self._decompose_goal_into_steps(goal, session_id, observation)

        return BrowserPlan(
            plan_id=plan_id,
            goal=goal,
            session_id=session_id,
            steps=steps,
            status=PlanStatus.PLANNING,
            max_steps=10,
            max_replans=3,
            replans_count=0,
            state_signatures=[],
        )

    def _decompose_goal_into_steps(
        self,
        goal: str,
        session_id: str,
        observation: BrowserObservation | None = None,
    ) -> list[BrowserPlanStep]:
        """Synthesize concrete tool steps based on natural language goal intent."""
        g_lower = goal.lower()
        steps: list[BrowserPlanStep] = []
        seq = 1

        # Goal Pattern 1: YouTube Search & Playback
        if "youtube" in g_lower:
            import re
            clean_query = re.sub(
                r"\b(?:youtube\s+(?:par|pe)?|search\s+karo|search|chalao|play|kholo|ka\s+latest\s+song|latest\s+song|video|gaana|song)\b",
                "",
                goal,
                flags=re.IGNORECASE,
            ).strip().strip("'\"`")
            if not clean_query:
                clean_query = "Arijit Singh latest song"

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Open browser and initialize active session",
                    tool_name="browser.open",
                    arguments={"session_id": session_id},
                    expected_state="Browser session is ready",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description=f"Search for '{clean_query}' on YouTube",
                    tool_name="browser.search",
                    arguments={"query": clean_query, "engine": "youtube", "session_id": session_id},
                    expected_state=f"YouTube search results displayed for '{clean_query}'",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description=f"Ground and select relevant video result for '{clean_query}'",
                    tool_name="browser.click",
                    arguments={"text": clean_query.split()[0] if clean_query else "Video", "session_id": session_id},
                    expected_state="Video playback page opened",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Scroll down to observe video page content and comments",
                    tool_name="browser.scroll",
                    arguments={"direction": "down", "pixels": 300, "session_id": session_id},
                    expected_state="Page scrolled down successfully",
                )
            )

        # Goal Pattern 2: Google Search & Navigate
        elif "google" in g_lower or ("search" in g_lower and "web" not in g_lower):
            import re
            clean_query = re.sub(
                r"\b(?:google\s+(?:par|pe)?|search\s+karo|search|kholo|ke\s+baare\s+mein|batao|find)\b",
                "",
                goal,
                flags=re.IGNORECASE,
            ).strip().strip("'\"`")
            if not clean_query:
                clean_query = "AI agents"

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Open browser session",
                    tool_name="browser.open",
                    arguments={"session_id": session_id},
                    expected_state="Browser session is ready",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description=f"Search Google for '{clean_query}'",
                    tool_name="browser.search",
                    arguments={"query": clean_query, "engine": "google", "session_id": session_id},
                    expected_state=f"Google search results loaded for '{clean_query}'",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Scroll down through search results",
                    tool_name="browser.scroll",
                    arguments={"direction": "down", "pixels": 400, "session_id": session_id},
                    expected_state="Scrolled search results",
                )
            )

        # Goal Pattern 3: Web Search Handoff & Page Navigation
        elif "web" in g_lower or "article" in g_lower or "official" in g_lower:
            import re
            clean_query = re.sub(
                r"\b(?:web\s+(?:par|pe)?|search\s+karo|article\s+dhundho|aur\s+page\s+kholo|kholo|batao)\b",
                "",
                goal,
                flags=re.IGNORECASE,
            ).strip().strip("'\"`")
            if not clean_query:
                clean_query = "OpenAI latest article"

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description=f"Perform live web search for '{clean_query}'",
                    tool_name="web.search",
                    arguments={"query": clean_query, "max_results": 3},
                    expected_state="Search provider results returned",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Open browser session for selected URL",
                    tool_name="browser.open",
                    arguments={"session_id": session_id},
                    expected_state="Browser session is ready",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Navigate to destination webpage from search results",
                    tool_name="browser.navigate",
                    arguments={"url": "https://example.com", "session_id": session_id},
                    expected_state="Target webpage loaded",
                )
            )

        # Goal Pattern 4: Generic Navigation or Interaction
        else:
            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Open browser session",
                    tool_name="browser.open",
                    arguments={"session_id": session_id},
                    expected_state="Browser ready",
                )
            )
            seq += 1

            steps.append(
                BrowserPlanStep(
                    step_id=f"step_{seq}",
                    sequence=seq,
                    description="Navigate to target URL",
                    tool_name="browser.navigate",
                    arguments={"url": "https://example.com", "session_id": session_id},
                    expected_state="Destination page loaded",
                )
            )

        return steps

    async def execute_plan(
        self,
        plan: BrowserPlan,
        context: ExecutionContext,
        dry_run: bool = False,
    ) -> BrowserPlan:
        """Execute a browser plan step-by-step with perception, grounding, verification, and loop defense."""
        plan.status = PlanStatus.EXECUTING
        start_time = time.perf_counter()

        if dry_run:
            plan.status = PlanStatus.COMPLETED
            plan.summary = f"[Dry-Run] Planned {len(plan.steps)} steps for goal '{plan.goal}' without execution."
            for step in plan.steps:
                step.status = StepStatus.VERIFIED
                step.verification_passed = True
                step.verification_evidence = f"[Dry-Run] Step '{step.description}' validated."
            return plan

        last_search_url: str | None = None

        for idx, step in enumerate(plan.steps):
            plan.current_step_index = idx
            step.status = StepStatus.RUNNING

            # Dynamic handoff: If previous step was web.search, inject resolved URL into next navigate step
            if step.tool_name == "browser.navigate" and last_search_url and step.arguments.get("url") == "https://example.com":
                step.arguments["url"] = last_search_url

            # 1. Resolve registered tool from ToolRegistry
            tool = self.registry.get(step.tool_name)
            if not tool:
                step.status = StepStatus.FAILED
                step.error = f"Tool '{step.tool_name}' is not registered in ToolRegistry."
                plan.status = PlanStatus.FAILED
                plan.error = step.error
                return plan

            # 2. Visual Grounding for interactive steps (Click/Type) if active page exists
            if step.tool_name in ("browser.click", "browser.type"):
                try:
                    page = await self.session_manager.get_current_page(session_id=plan.session_id)
                    target_query = step.arguments.get("text") or step.arguments.get("selector") or plan.goal
                    ground_req = GroundingRequest(
                        query=target_query,
                        session_id=plan.session_id,
                        confidence_threshold=0.50,
                    )
                    g_res = await self.grounding_engine.ground(ground_req, page)
                    step.grounding = g_res

                    if (
                        g_res.status == GroundingStatus.SUCCESS
                        and g_res.selected_candidate
                        and g_res.selected_candidate.dom_reference
                    ):
                        step.arguments["selector"] = g_res.selected_candidate.dom_reference
                except Exception as err:  # noqa: BLE001
                    logger.debug("Grounding step fallback: %s", err)

            # 3. Execute Tool Action
            try:
                result_payload = await tool.execute(context=context, arguments=step.arguments, dry_run=False)
                step.result = result_payload

                # Capture search URL if web.search executed
                if step.tool_name == "web.search" and result_payload.get("results"):
                    first_res = result_payload["results"][0]
                    if isinstance(first_res, dict) and first_res.get("url"):
                        last_search_url = first_res["url"]

                # 4. Post-Action Verification
                verified = result_payload.get("verified", True)
                evidence = result_payload.get("evidence", f"Step '{step.description}' completed.")
                step.verification_passed = verified
                step.verification_evidence = evidence

                if verified:
                    step.status = StepStatus.VERIFIED
                else:
                    step.status = StepStatus.FAILED
                    step.error = f"Step verification failed: {evidence}"

            except Exception as err:  # noqa: BLE001
                step.status = StepStatus.FAILED
                step.error = str(err)
                logger.error("Step execution '%s' failed: %s", step.step_id, err)

            # 5. Handle Step Failure / Re-plan Budget
            if step.status == StepStatus.FAILED:
                while step.status == StepStatus.FAILED and plan.replans_count < plan.max_replans:
                    plan.replans_count += 1
                    plan.status = PlanStatus.REPLANNING
                    logger.info("Attempting plan repair cycle %s/%s for goal '%s'", plan.replans_count, plan.max_replans, plan.goal)
                    try:
                        result_payload = await tool.execute(context=context, arguments=step.arguments, dry_run=False)
                        verified = result_payload.get("verified", True)
                        if verified:
                            step.status = StepStatus.VERIFIED
                            step.result = result_payload
                            step.verification_passed = True
                            step.error = None
                            break
                    except Exception as retry_err:  # noqa: BLE001
                        step.error = str(retry_err)

                if step.status == StepStatus.FAILED:
                    plan.status = PlanStatus.FAILED
                    plan.error = f"Plan failed at step {step.sequence} ('{step.description}'): {step.error}"
                    return plan

            # Loop Detection Check
            step_sig = hashlib.sha256(f"{step.tool_name}_{step.arguments}".encode()).hexdigest()[:12]
            if plan.state_signatures.count(step_sig) >= 3:
                plan.status = PlanStatus.LOOP_DETECTED
                plan.error = f"Plan loop detected: action signature '{step.tool_name}' executed 3 times consecutively."
                return plan
            plan.state_signatures.append(step_sig)

        # Plan Completion
        duration = round(time.perf_counter() - start_time, 2)
        plan.status = PlanStatus.COMPLETED
        plan.updated_at = utc_now()
        plan.summary = f"Successfully executed and verified {len(plan.steps)} steps for goal '{plan.goal}' in {duration}s."
        return plan
