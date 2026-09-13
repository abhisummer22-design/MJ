# Clear Chat Task Observer & State Reconciliation Report

**Project:** MJ Assistant Monorepo  
**Date:** 2026-09-13  
**Target:** Task Lifecycle Observer & Clear Chat Notification Synchronization  
**Author:** Antigravity Engineering (Grok / Caveman Persona)

---

## 1. Executive Summary

When running the `clear chat` command, chat history was successfully cleared and the confirmation `"Chat history cleared."` was rendered. However, old "Failed Task" cards remained visible in the top-left of the Dashboard:
- `system.find_window(executable_name="Discord")`
- `system.find_window(executable_name="Rabbit")`

These cards displayed `Retry`, `Dismiss`, and `×`.

Rather than hiding the cards with CSS or deleting tasks upon clearing chat, an architectural root-cause audit was performed across `apps/mj-engine` and `apps/desktop`. Both the backend task observer filtering, the startup recovery reconciliation, and the frontend event/state synchronization were repaired.

All 28/28 Playwright E2E tests, 182/182 Vitest unit tests, and 1005/1005 backend Pytest unit tests pass with zero errors.

---

## 2. Root Cause Analysis

### 2.1 Why the Two Failed Task Cards Were Visible
1. **Nature of the Records:** The two tasks (`voice_task_47ba2ad9` for Rabbit and `voice_task_eb197f9c` for Discord) were **stale 0-step interrupted tasks** originating from previous engine runs.
2. **Startup Task Recovery Defect (`task_store.py`):** On startup, `recover_interrupted_tasks()` transitioned all 0-step in-flight/interrupted tasks into `TaskStatus.FAILED` with `error_message="INTERRUPTED_BEFORE_FIRST_STEP"`. However, it omitted setting `ctx["dismissed"] = True` or `ctx["notifiable"] = False` on these records.
3. **Proactive Observer Inundation (`observers.py`):** `observe_failed_tasks()` queried `list_tasks(statuses=[TaskStatus.FAILED.value])` and surfaced every failed task indiscriminately. Because it did not filter out `INTERRUPTED_BEFORE_FIRST_STEP` or non-notifiable tasks, these dead 0-step tasks were surfaced as active notification cards on every startup, mount, page refresh, and polling interval.
4. **Frontend In-Memory Disconnect (`SuggestionsStrip.tsx` & `App.tsx`):**
   - `SuggestionsStrip` maintained its suggestions in an isolated React state component without subscribing to chat reset events.
   - When `clear chat` was executed, `App.tsx` cleared conversation history and messages, but never signalled the task observer or `SuggestionsStrip` to reconcile its displayed cards.
   - Even if refreshed, the backend observer was still serving the stale 0-step tasks.

### 2.2 Stale Database Records vs Frontend Stale State
The issue was a combination of **both**:
- **Backend Stale Database Records:** Stale 0-step tasks were stored as `FAILED` without non-notifiable/dismissed markers, and the observer returned non-actionable tasks.
- **Frontend Stale State:** `SuggestionsStrip` had no refresh trigger upon clearing chat, leaving existing in-memory cards mounted.

---

## 3. Architecture & Implementation

### 3.1 Strict Separation: Chat History ≠ Task History
`clear chat` continues to clear:
- Session chat messages in the persistent database (`DELETE /sessions/{session_id}/messages`)
- In-memory chat messages in `useChatStore`
- In-memory conversation context and working context

It **NEVER** deletes task records from the database. Legitimate task history is preserved intact.

### 3.2 Task Observer Filtering & Lifecycle Synchronization

#### `apps/mj-engine/mj/agent/task_store.py`
- In `recover_interrupted_tasks()`:
  - When transitioning 0-step tasks (`completed_count == 0`) to `FAILED`, it sets `ctx["dismissed"] = True` and `ctx["notifiable"] = False`.
  - Also sweeps existing legacy `FAILED` tasks with `error_message="INTERRUPTED_BEFORE_FIRST_STEP"` and backfills `ctx["dismissed"] = True` and `ctx["notifiable"] = False`.
- In `cancel_task()` / `dismiss_task()`:
  - Sets `ctx["dismissed"] = True` and `ctx["notifiable"] = False`, sets status `CANCELLED`, and updates `completed_at`.

#### `apps/mj-engine/mj/proactive/observers.py`
- In `observe_failed_tasks()`:
  - Filters out records where `ctx.get("dismissed") is True` or `ctx.get("notifiable") is False`.
  - Filters out records where `record.error_message == "INTERRUPTED_BEFORE_FIRST_STEP"`.
  - Filters out records where `record.summary` contains `"interrupted before completing first step"` or `"dismissed"`.
  - Ensures only **genuinely actionable failed tasks** (e.g. runtime tool execution failures requiring user attention) are surfaced.
- In `observe_resumable_tasks()`:
  - Filters out `ctx.get("notifiable") is False`.

### 3.3 Frontend Task Observer Reconciliation

#### `apps/desktop/src/state/chatStore.ts`
- Added `taskRefreshTrigger: number` to `ChatState`.
- Added `triggerTaskRefresh: () => void` action that increments `taskRefreshTrigger` and dispatches `"mj:refresh-tasks"` DOM event.
- In `clearMessages()`, increments `taskRefreshTrigger` and dispatches `"mj:refresh-tasks"`.

#### `apps/desktop/src/components/proactive/SuggestionsStrip.tsx`
- Subscribes to `taskRefreshTrigger` in `useChatStore`.
- Subscribes to `"mj:refresh-tasks"` window event.
- On refresh, re-fetches `/proactive/suggestions` and immediately replaces the in-memory suggestions array with the reconciled list from the backend.
- Reconciles the local `dismissed` ID set.

#### `apps/desktop/src/App.tsx`
- On `localCommand === "CLEAR_CHAT"`, calls `triggerTaskRefresh()` after clearing conversation history and messages.
- Active in-flight agent tasks (`activeAgentTask`) remain untouched in store.

#### `apps/desktop/src/hooks/useWebSocket.ts`
- On terminal agent events (`AGENT_COMPLETED`, `AGENT_FAILED`, `AGENT_CANCELLED`, `AGENT_ABORTED`), calls `triggerTaskRefresh()` to update suggestions strip immediately without waiting for 60-second polling.

---

## 4. Verification Results

### 4.1 Automated Backend Unit Tests (`pytest`)
- `apps/mj-engine/mj/tests/unit/test_proactive.py`:
  - `test_observe_failed_tasks_surfaces_failed_task`: PASSED
  - `test_observe_failed_tasks_ignores_stale_zero_step_interrupted_tasks`: PASSED
  - `test_observe_failed_tasks_ignores_dismissed_or_non_notifiable_tasks`: PASSED
- `apps/mj-engine/mj/tests/unit/test_task_persistence.py`:
  - `test_recover_interrupted_tasks_with_zero_steps_marks_failed`: PASSED
  - `test_recover_interrupted_tasks_reconciles_existing_zero_step_failed_tasks`: PASSED
- **Total Backend Unit Tests:** 1005 passed in 21.87s (100% pass rate).

### 4.2 Automated Frontend Unit Tests (`vitest`)
- `apps/desktop/src/test/SuggestionsStrip.test.tsx`:
  - `refreshes suggestions when mj:refresh-tasks event fires and removes stale tasks`: PASSED
  - `dismisses a failed task and calls dismissTask endpoint`: PASSED
  - `retries a failed task when clicking Retry`: PASSED
  - `cancels a resumable task when clicking Cancel`: PASSED
- `apps/desktop/src/test/clearChatCommand.test.tsx`:
  - `clears chat, triggers task observer refresh, and keeps legitimate active tasks visible`: PASSED
  - `preserves Orbital configuration and task state intact when clearing chat`: PASSED
- **Total Frontend Unit Tests:** 30 test files, 182 passed in 4.67s (100% pass rate).

### 4.3 TypeScript Typecheck & Production Build
- `tsc --noEmit`: 0 errors.
- `vite build`: Built cleanly in 2.95s.

### 4.4 Playwright E2E Tests
- `apps/desktop/e2e/tasks.spec.ts`:
  - `resumable task displays Resume and Cancel options, and Resume functions`: PASSED
  - `resumable task Cancel button cancels task and removes banner`: PASSED
  - `failed task displays Retry and Dismiss options, and Dismiss functions`: PASSED
  - `failed task Retry button re-executes task`: PASSED
  - `clear chat refreshes task observer and reconciles state without deleting active tasks`: PASSED
- **Total Playwright E2E Suite:** 28 passed across all suites (Orbital, Smoke, Tasks).

### 4.5 Production Database Reconciliation (`data/mj.db`)
Inspected and ran recovery on `data/mj.db`:
- `voice_task_47ba2ad9` and `voice_task_eb197f9c` transitioned to `{"dismissed": true, "notifiable": false}` while keeping status `FAILED`.
- `observe_failed_tasks()` on `data/mj.db` now returns `[]`.
- Stale cards are completely gone on startup, mount, reload, polling, and after clear chat.
