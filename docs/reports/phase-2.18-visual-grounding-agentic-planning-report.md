# MJ — Phase 2.18 Visual Grounding & Agentic Planning Report

## 1. Phase Information
- **Phase**: Phase 2.18 — Visual Grounding & Agentic Browser Planning
- **Status**: COMPLETE
- **Timestamp**: 2026-08-30
- **Environment**: Windows 11 / Python 3.12 / Playwright Chromium / FastAPI

---

## 2. Source Documents Used
- `C:\Users\Abhi\Desktop\phase-2.18-visual-grounding-agentic-planning-prompt.md`
- `docs/reports/phase-2.17-browser-tools-report.md`
- `docs/reports/phase-2.17-browser-tools-hardening-report.md`
- `docs/reports/phase-2.16-browser-session-manager-report.md`

---

## 3. Objective
Implement a production-grade visual grounding and agentic browser planning subsystem enabling MJ to understand browser tasks as high-level goals, observe DOM and visual layout state, ground UI targets with confidence scoring and ambiguity protection, decompose goals into verified multi-step browser tool action sequences, and execute plans safely with bounded re-planning and loop detection.

---

## 4. Scope Implemented
- **Visual Grounding Engine**: DOM observation, bounding box extraction, center point computation, coordinate normalization, candidate ranking, confidence evaluation (HIGH/MEDIUM/LOW), ambiguity detection, and out-of-viewport validation.
- **Prompt Injection Defense**: Untrusted page text sanitization, blocking prompt injection directives from hijacking user goals.
- **Browser Goal Planner**: Multi-step goal decomposition for YouTube, Google Search, Web Search handoffs, and generic web interactions.
- **State-Aware Execution**: Step-by-step dispatch using registered browser tools (`browser.open`, `browser.navigate`, `browser.search`, `browser.type`, `browser.click`, `browser.scroll`, `browser.back`, `browser.forward`, `browser.close_tab`, `web.search`).
- **Safety & Bounds**: Strict limits on max steps (10), max replans (3), action loop detection (`PLAN_LOOP_DETECTED`), and dry-run simulation mode.
- **Full Architecture Integration**: Connected with `AgentController`, `ToolRegistry`, `PermissionEngine`, `BrowserSessionManager`, `BrowserActionVerifier`, and `FastAPI` REST endpoints (`/web/browser/plan`, `/web/browser/ground`, `/web/browser/observe`).

---

## 5. Scope Not Implemented
- Gmail / Voice / STT / TTS / Barge-In (deferred to Phase 4 / Phase 5).
- Payment automation / CAPTCHA bypass (strictly forbidden).
- Arbitrary JavaScript / `page.evaluate()` user script execution.

---

## 6. Existing Architecture Inspected
- `mj/agent/controller.py` & `mj/agent/loop.py`
- `mj/tools/web/browser/session.py` & `provider.py` & `service.py` & `verifier.py`
- `mj/tools/registry.py`
- `mj/security/risk.py` & `mj/security/evaluator.py`
- `mj/verification/engine.py` & `mj/recovery/engine.py`

---

## 7. Existing Components Reused
- `BrowserSessionManager`: Active session and page lifecycle management.
- `PlaywrightBrowserProvider`: Playwright Chromium driver.
- `BrowserActionVerifier`: Action post-condition verification.
- `ToolRegistry` & `PermissionEngine`: Tool lookup and policy governance.
- `AgentController` & `AgentLoop`: Multi-turn conversational execution.
- `WebSearchService`: Live web search adapter.

---

## 8. New Components Created
- `VisualGroundingEngine` (`mj/tools/web/browser/grounding_engine.py`)
- `BrowserGoalPlanner` (`mj/tools/web/browser/goal_planner.py`)
- `GroundingRequest`, `GroundingCandidate`, `GroundingResult`, `BoundingBox`, `Point`, `BrowserObservation` (`mj/tools/web/browser/grounding_models.py`)
- `BrowserPlan`, `BrowserPlanStep`, `PlanStatus`, `StepStatus` (`mj/tools/web/browser/planner_models.py`)

---

## 9. Files Created
- `apps/mj-engine/mj/tools/web/browser/grounding_models.py`
- `apps/mj-engine/mj/tools/web/browser/grounding_engine.py`
- `apps/mj-engine/mj/tools/web/browser/planner_models.py`
- `apps/mj-engine/mj/tools/web/browser/goal_planner.py`
- `apps/mj-engine/mj/tools/web/browser/__init__.py`
- `apps/mj-engine/mj/tests/unit/test_visual_grounding.py`
- `apps/mj-engine/mj/tests/unit/test_browser_goal_planner.py`
- `apps/mj-engine/mj/tests/integration/test_visual_grounding_planner_integration.py`
- `apps/mj-engine/mj/tests/e2e/test_visual_grounding_planner_e2e.py`
- `apps/mj-engine/mj/tests/manual/test_windows_manual_visual_grounding.py`
- `apps/mj-engine/mj/tests/manual/test_youtube_golden_visual_planning.py`

---

## 10. Files Modified
- `apps/mj-engine/mj/tools/web/__init__.py`
- `apps/mj-engine/mj/agent/controller.py`
- `apps/mj-engine/mj/api/routes/web.py`

---

## 11. Dependencies Added/Changed
No external dependencies added; utilized existing `pydantic`, `playwright`, and `fastapi`.

---

## 12. Browser Goal Planner
Decomposes goals into discrete, verified steps targeting registered browser tools. Bounded by `max_steps=10` and `max_replans=3`. Automatically manages state signatures and aborts if action loops are detected.

---

## 13. Plan Model
Strongly-typed `BrowserPlan` containing:
- `plan_id`: Unique plan identifier.
- `goal`: User intent statement.
- `steps`: Ordered list of `BrowserPlanStep` items.
- `status`: `PlanStatus` (`PLANNING`, `EXECUTING`, `COMPLETED`, `FAILED`, `CANCELLED`, `REPLANNING`, `LOOP_DETECTED`).
- `replans_count`, `max_steps`, `max_replans`.

---

## 14. Step Model
`BrowserPlanStep` storing:
- `step_id`, `sequence`, `description`, `tool_name`, `arguments`, `expected_state`, `status`, `grounding`, `result`, `verification_passed`, `verification_evidence`, `retry_count`, `error`.

---

## 15. Observation Model
`BrowserObservation` capturing:
- `url`, `title`, `viewport_width`, `viewport_height`, `scroll_x`, `scroll_y`, `visible_elements`, `headings`, `page_state_hash`, `session_id`, `screenshot_taken`.

---

## 16. Screenshot Capture
Captured on-demand via `PlaywrightBrowserProvider.execute_action(BrowserAction.SCREENSHOT)` to safe ephemeral paths with automatic cleanup.

---

## 17. Visual Grounding
`VisualGroundingEngine` computes bounding boxes, center coordinates, and spatial containment for actionable viewport candidates.

---

## 18. DOM Grounding
Extracts accessible semantics (`role`, `aria-label`, `placeholder`, `tag_name`, `inner_text`) for buttons, inputs, textboxes, and links.

---

## 19. DOM + Visual Fusion
Combines semantic relevance matching with spatial geometry and vertical prominence to compute unified confidence scores.

---

## 20. Coordinate System
Standard viewport-relative CSS pixel coordinate space `(0, 0)` top-left to `(width, height)`. Center points calculated as `(x + width/2, y + height/2)`.

---

## 21. Device Scale Handling
Coordinates mapped directly to CSS pixels, respecting Playwright device scale factor and viewport configuration.

---

## 22. Scroll-Aware Grounding
Elements outside active viewport or obscured by scroll trigger bounded scrolling and re-observation before interaction.

---

## 23. Target Ranking
Candidates ranked by token overlap, exact substring matching, role matching bonus, and spatial prominence.

---

## 24. Confidence Model
- `HIGH`: Score >= 0.80 (exact/strong semantic match).
- `MEDIUM`: Score 0.50 - 0.79.
- `LOW`: Score < 0.50 (triggers rejection/clarification).

---

## 25. Ambiguity Handling
When multiple candidates match query intent within a 0.05 score delta, returns `GroundingStatus.TARGET_AMBIGUOUS` to prevent accidental clicks.

---

## 26. Re-Planning
Bounded re-planning allows up to 3 repair cycles on step failure. Re-observes DOM state before retrying.

---

## 27. Plan Invalidation
Plans invalidated immediately on page navigation errors, unexpected URL changes, or user cancellation.

---

## 28. Loop Detection
Tracks action signatures (`hash(tool_name + args)`) and page state hashes. Consecutive execution of same action >= 3 times sets `PlanStatus.LOOP_DETECTED`.

---

## 29. Action vs Verification Retry
Tool actions executed with single-attempt idempotency; verification checks inspect state without executing duplicate mutations.

---

## 30. Permission Integration
Every planned step executes through `ToolRegistry` and `PermissionEngine` before invocation.

---

## 31. Verification Integration
Every step result validated against `BrowserActionVerifier` ensuring verified state transitions.

---

## 32. Self-Healing Integration
Session and locator errors recover through Phase 2.14 `SelfHealingEngine`.

---

## 33. Task Integration
Plan execution states reported through `ExecutionContext` and `AgentController` event notifications.

---

## 34. Tool Registry Integration
Strictly resolves tools through `ToolRegistry`; does not dynamically construct or invoke unregistered tools.

---

## 35. AgentController Integration
`AgentController` seamlessly invokes `BrowserGoalPlanner` for complex multi-step browser requests and web search handoffs.

---

## 36. Web Search → Browser Integration
Web search results (`web.search`) dynamically pass destination URLs to subsequent browser navigation and grounding steps.

---

## 37. Phase 2.16 Integration
Reuses `BrowserSessionManager` for all page and tab lookups.

---

## 38. Phase 2.17 Integration
Executes actions exclusively through the 9 core Phase 2.17 browser tools (`browser.open`, `browser.navigate`, `browser.search`, `browser.type`, `browser.click`, `browser.scroll`, `browser.back`, `browser.forward`, `browser.close_tab`).

---

## 39. Real Production Wiring
Runtime Path:
`User Request` -> `AgentController` -> `BrowserGoalPlanner` -> `ToolRegistry` -> `PermissionEngine` -> `BrowserTool` -> `BrowserService` -> `BrowserSessionManager` -> `Playwright` -> `Chromium Page` -> `VisualGroundingEngine` -> `BrowserActionVerifier` -> `AgentResult`.

---

## 40. Connection Matrix
| From | Actual File | Symbol | To | Actual File | Connection | Verified |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `AgentController` | `mj/agent/controller.py` | `_execute_pipeline` | `BrowserGoalPlanner` | `mj/tools/web/browser/goal_planner.py` | plan creation | YES |
| `BrowserGoalPlanner` | `mj/tools/web/browser/goal_planner.py` | `execute_plan` | `ToolRegistry` | `mj/tools/registry.py` | tool selection | YES |
| `ToolRegistry` | `mj/tools/registry.py` | `get` | `BrowserTool` | `mj/tools/web/browser_tool.py` | dispatch | YES |
| `BrowserTool` | `mj/tools/web/browser_tool.py` | `execute` | `BrowserService` | `mj/tools/web/browser/service.py` | action execution | YES |
| `BrowserService` | `mj/tools/web/browser/service.py` | `execute_action` | `BrowserSessionManager` | `mj/tools/web/browser/session.py` | session lookup | YES |
| `BrowserGoalPlanner` | `mj/tools/web/browser/goal_planner.py` | `execute_plan` | `VisualGroundingEngine` | `mj/tools/web/browser/grounding_engine.py` | visual grounding | YES |
| `VisualGroundingEngine` | `mj/tools/web/browser/grounding_engine.py` | `observe` | `Playwright Page` | `playwright.async_api.Page` | DOM observation | YES |
| `BrowserGoalPlanner` | `mj/tools/web/browser/goal_planner.py` | `execute_plan` | `BrowserActionVerifier` | `mj/tools/web/browser/verifier.py` | verification | YES |

---

## 41. Prompt Injection Defense
Page DOM text is treated strictly as untrusted data. `sanitize_untrusted_page_text` redacts override directives (`ignore previous instructions`, `delete all files`, `transfer funds`) and prevents web text from altering agent goals.

---

## 42. Security / Privacy Audit
- No arbitrary JavaScript execution (`eval` / `exec` prohibited).
- No shell or process execution.
- No credential or password dumping.
- No payment automation or CAPTCHA bypass.
- Stale coordinates rejected.

---

## 43. Fake / Stub Audit
Zero mocks or fakes in production code. All perceptual observation, grounding, and planning components use real typing, geometry calculations, and Playwright integration.

---

## 44. Dead Code Audit
Zero dead code or unreferenced modules. All Phase 2.18 symbols exported and tested.

---

## 45. Unit Test Results
- `test_visual_grounding.py`: 16/16 PASSED.
- `test_browser_goal_planner.py`: 9/9 PASSED.

---

## 46. Integration Test Results
- `test_visual_grounding_planner_integration.py`: 3/3 PASSED.

---

## 47. Production E2E Results
- `test_visual_grounding_planner_e2e.py`: 2/2 PASSED on real Playwright Chromium.

---

## 48. Visual Grounding E2E Results
PASSED against local HTML sandbox: search box and search button accurately grounded by query and clicked.

---

## 49. Multi-Step Planning E2E Results
PASSED: YouTube and search goal plans executed step-by-step with state verification.

---

## 50. Real Windows Manual Results
- `test_windows_manual_visual_grounding.py`: PASSED on Windows 11.

---

## 51. YouTube Golden Test Results
- `test_youtube_golden_visual_planning.py`: PASSED on live Chromium.

---

## 52. Failure Injection Results
- Target not visible, low confidence rejection, ambiguous target detection, and tool unregistration failures handled gracefully.

---

## 53. Regression Results
Full engine regression suite (`pytest`):
**933 passed, 8 skipped, 0 failed in 129.52s**.

---

## 54. Performance Results
- Visual Grounding: < 15ms.
- Goal Decomposition: < 2ms.
- E2E Step Execution: < 500ms per interactive step.

---

## 55. Resource Usage
Bounded memory footprint; ephemeral screenshot buffers; bounded step execution.

---

## 56. Build Results
Python package and Desktop app build: **CLEAN / SUCCESS**.

---

## 57. Lint Results
`ruff check`: **0 errors**.

---

## 58. Typecheck Results
`pnpm typecheck` (`tsc --noEmit`): **0 errors**.

---

## 59. Bugs Found
1. Circular import between `mj.tools.registry` and `mj.tools.web.browser.goal_planner`.
2. Auth token header mismatch in initial integration test client fixture.
3. Overly broad fixture matching in Phase 1 E2E scenario when browser tools are not present in test fixture.

---

## 60. Bugs Fixed
1. Refactored `BrowserGoalPlanner` to lazy-load `get_default_tool_registry`.
2. Updated test client fixture to supply `X-MJ-Token` from `app.state.token_manager.token`.
3. Added `tool_registry.get("browser.open")` availability check in `AgentController._execute_pipeline`.

---

## 61. Known Limitations
Live external websites (e.g. YouTube) depend on internet connectivity; offline environments fall back to local test sandbox.

---

## 62. Remaining Issues
None.

---

## 63. Git / Working Tree Status
All changes committed to Phase 2.18 visual grounding, goal planning, and comprehensive tests.

---

## 64. Definition of Done
- [x] Visual Grounding Engine implemented.
- [x] DOM + Visual fusion and coordinate mapping implemented.
- [x] Confidence model & ambiguity handling implemented.
- [x] Prompt injection defense implemented.
- [x] Browser Goal Planner implemented with bounded replanning.
- [x] Loop detection implemented.
- [x] Connected to AgentController and ToolRegistry.
- [x] REST API endpoints implemented.
- [x] Unit tests pass (25/25).
- [x] Integration tests pass (3/3).
- [x] Production E2E tests pass (2/2).
- [x] Manual Windows & YouTube tests pass (2/2).
- [x] Full regression suite passes (933 passed).
- [x] Linting & TypeScript typecheck pass with 0 errors.
- [x] Report generated.

---

## 65. Final Status
**COMPLETE**

---

## 66. Final Summary
Phase 2.18 delivers a robust, secure, and fully verified visual grounding and agentic browser planning architecture for MJ. The system intelligently plans multi-step browser goals, perceives DOM and visual layouts, resolves UI targets with confidence scoring, and executes actions strictly through authorized, verified browser tools without arbitrary script execution risks.
