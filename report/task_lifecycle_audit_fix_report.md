# Task Lifecycle & Unfinished Task Resolution Audit and Fix Report

**Project:** MJ Assistant Monorepo  
**Date:** 2026-09-12  
**Target:** Task Lifecycle Engine & Desktop UI Unfinished Task System  
**Author:** Antigravity Engineering  

---

## 1. Executive Summary

A comprehensive audit was performed across the task lifecycle engine (`apps/mj-engine`) and desktop frontend (`apps/desktop`). The issue reported was that the MJ dashboard displayed persistent "Unfinished task" banners with a "Resume" button for voice tasks:
- `[voice] system.open_application(application_name='Discord') — stopped after 0 of 1 steps`
- `[voice] system.find_window(executable_name='Discord') — stopped after 0 of 1 steps`
- `[voice] system.find_window(executable_name='Rabbit') — stopped after 0 of 1 steps`

Rather than cosmetically hiding the banners, this implementation addresses the root architectural causes across the backend database, task lifecycle transitions, proactive observer classification, voice argument resolution, REST endpoints, and desktop UI interaction.

All 19/19 Playwright E2E tests, 154/154 Vitest unit tests, and 984+ backend pytest suite tests pass with 0 errors.

---

## 2. Root Cause Analysis

### 2.1 Flawed Startup Task Recovery (`task_store.py`)
- **Previous Behavior:** On engine startup, `recover_interrupted_tasks()` unconditionally executed `mark_statuses_bulk()` moving all `RUNNING` and `CREATED` tasks into `INTERRUPTED` with summary `"Interrupted when the engine stopped; can be resumed."`.
- **Defect:** It made no distinction between tasks that had completed partial work (`done > 0`) and tasks that stopped or failed before completing their first step (`done == 0`).
- **Impact:** Failed or crashed tasks at 0 of 1 steps were perpetually marked `INTERRUPTED` on every restart.

### 2.2 Proactive Observer Lumping & Missing Zero-Step Protection (`observers.py`)
- **Previous Behavior:** `observe_resumable_tasks()` queried `RESUMABLE_STATUSES = (PAUSED, INTERRUPTED)` and created suggestions with `title="Unfinished task"`, `detail=f'"{user_request}" stopped after {done} of {total} steps'`, and `action="resume_task"`.
- **Defect:** It did not filter out zero-step tasks (`done == 0`). A task that completed 0 steps never made progress and should never be offered as an unfinished resumable task.
- **Impact:** Any task in `INTERRUPTED` or `PAUSED` with 0 steps was displayed on the dashboard with only a "Resume" button.

### 2.3 Voice Argument Resolution Mismatch
- **Defect:** Gemini Live voice function calls passed `application_name: 'Discord'` to `system.open_application` (which expected `query` or legacy `application` in `execute()`) and `executable_name: 'Discord'` to `system.find_window` (which expected `target` or `process_name`).
- **Impact:** These tool calls triggered argument validation or target errors before step completion, leaving the tasks in an unfinalized state.

### 2.4 Frontend Action Deficiencies (`SuggestionsStrip.tsx`)
- **Defect:** The desktop UI only rendered a single "Resume" action for resumable tasks. The dismiss "×" button only updated local React component state in memory without persisting the cancellation/dismissal to the backend database.
- **Impact:** Refreshing the page or restarting the app caused the banners to reappear immediately.

---

## 3. Architecture & Implementation Details

### 3.1 Task Lifecycle State Machine
Strict lifecycle state transitions are enforced:
```
       ┌───────────┐
       │  QUEUED   │ (CREATED / PLANNING)
       └─────┬─────┘
             │
             ▼
       ┌───────────┐
       │  RUNNING  │
       └─────┬─────┘
             │
   ┌─────────┼──────────┬──────────┐
   ▼         ▼          ▼          ▼
┌─────┐ ┌─────────┐ ┌────────┐ ┌───────────┐
│DONE │ │ FAILED  │ │ PAUSED │ │CANCELLED  │
└─────┘ └────┬────┘ └───┬────┘ └───────────┘
             │          │
           RETRY      RESUME / CANCEL
             │          │
             ▼          ▼
       ┌───────────┐ ┌───────────┐
       │  RUNNING  │ │  RUNNING  │
       └───────────┘ └───────────┘
```

1. **`COMPLETED`**: Terminal state when all steps are completed and verified (`completed_at` recorded). Never appears in active banners.
2. **`FAILED`**: Terminal state when step execution or verification fails, or when a task stops before completing step 1 (`completed_at` recorded, with descriptive `error_message` and failure `summary`). Offered for Retry or Dismiss.
3. **`CANCELLED`**: Terminal state when explicitly cancelled or dismissed by the user (`completed_at` recorded). Never appears in active banners.
4. **`PAUSED` / `INTERRUPTED`**: Resumable state when paused by the user or interrupted mid-flight after at least one completed step (`done > 0`). Offered for Resume or Cancel.

### 3.2 Backend Enhancements

#### `apps/mj-engine/mj/agent/task_store.py`
- **Zero-Step Protection in Startup Recovery:**
  `recover_interrupted_tasks()` inspects all in-flight (`RUNNING`, `CREATED`) and legacy `INTERRUPTED` tasks:
  - If `completed_count == 0`: Transitions to `TaskStatus.FAILED`, `summary="Interrupted before completing first step."`, `error_message="INTERRUPTED_BEFORE_FIRST_STEP"`, `completed_at=now`.
  - If `completed_count > 0`: Transitions to `TaskStatus.INTERRUPTED`, `summary="Interrupted when the engine stopped; can be resumed."`.
- **Task Lifecycle Functions:**
  - `cancel_task(task_id, reason)`: Marks task `CANCELLED`, sets `completed_at=now`.
  - `dismiss_task(task_id)`: Marks task `CANCELLED`, sets `completed_at=now`.
  - `reset_task_for_retry(task_id)`: Resets all step statuses to `PENDING`, clears previous errors, sets status `RUNNING`, flags JSON modification in SQLAlchemy.
  - `_to_domain(record)`: Injects `task_id` into step dicts if omitted, ensuring domain validation resilience.

#### `apps/mj-engine/mj/agent/controller.py`
- Added `retry_task(task_id, request_id)`: Reloads and resets task steps, dispatches re-execution through `loop.run_task(task, state, exec_context)`.
- Added `cancel_task(task_id, reason)`: Directly cancels task via `task_store`.

#### `apps/mj-engine/mj/proactive/models.py` & `observers.py`
- Added `SuggestionKind.FAILED_TASK` and actions `RETRY_TASK`, `CANCEL_TASK`, `DISMISS_TASK`.
- Updated `observe_resumable_tasks()`: Ignores tasks where `done == 0`. Provides secondary action `CANCEL_TASK`.
- Added `observe_failed_tasks()`: Surfaces failed tasks with `severity=WARNING`, primary action `RETRY_TASK`, and secondary action `DISMISS_TASK`.
- Added `observe_failed_tasks` to `DEFAULT_OBSERVERS`.

#### `apps/mj-engine/mj/api/routes/tasks.py`
- Added `POST /tasks/{task_id}/cancel`: Cancels task and returns `TaskActionResponse`.
- Added `POST /tasks/{task_id}/dismiss`: Dismisses task, sets `CANCELLED` and returns `TaskActionResponse`.
- Added `POST /tasks/{task_id}/retry`: Reruns task and returns `TaskActionResponse`.

#### Tool Argument Normalization
- `OpenApplicationTool.execute()`: Supports `application_name`, `name`, and `app_name` aliases.
- `WindowControlArgs.normalize_arguments()`: Supports `executable_name`, `executable`, `process_name`, `process`, and `application_name` aliases.

### 3.3 Desktop UI Enhancements

#### `apps/desktop/src/types/api.ts` & `services/api.ts`
- Extended `Suggestion` interface with `failed_task`, `retry_task`, `cancel_task`, `dismiss_task`, `secondary_action`, and `status`.
- Added `api.cancelTask(taskId)`, `api.dismissTask(taskId)`, and `api.retryTask(taskId)`.

#### `apps/desktop/src/components/proactive/SuggestionsStrip.tsx`
- **Paused Tasks:**
  - Shows **Resume** button (calls `api.resumeTask()`).
  - Shows **Cancel** button (calls `api.cancelTask()`, removes banner immediately).
- **Failed Tasks:**
  - Shows failure reason / error in detail text.
  - Shows **Retry** button (calls `api.retryTask()`).
  - Shows **Dismiss** button (calls `api.dismissTask()`, removes banner immediately).
- **Close '×' Button:**
  - For task suggestions (`action_target`), calls `api.dismissTask()` to persist cancellation to backend database and immediately removes the banner.
- **Button Feedback & State:**
  - Buttons show active loading state (`"Resuming..."`, `"Cancelling..."`, `"Retrying..."`, `"Dismissing..."`).
  - Gracefully renders error message if an operation fails.

#### `apps/desktop/src/App.css`
- Added styles for `.suggestion-secondary-btn`, `.suggestion-retry-btn`, and `.suggestion-cancel-btn`.

---

## 4. Database Cleanup Verification

Running `recover_interrupted_tasks()` on `data/mj.db` migrated the 3 orphan voice tasks:
```
Previous state:
('voice_task_47ba2ad9', 'INTERRUPTED', 0 of 1 steps)
('voice_task_eb197f9c', 'INTERRUPTED', 0 of 1 steps)
('voice_task_4dac910e', 'INTERRUPTED', 0 of 1 steps)

Current migrated state:
('voice_task_47ba2ad9', 'FAILED', 'Interrupted before completing first step.', 'INTERRUPTED_BEFORE_FIRST_STEP')
('voice_task_eb197f9c', 'FAILED', 'Interrupted before completing first step.', 'INTERRUPTED_BEFORE_FIRST_STEP')
('voice_task_4dac910e', 'FAILED', 'Interrupted before completing first step.', 'INTERRUPTED_BEFORE_FIRST_STEP')
```
Zero tasks remain stuck in `INTERRUPTED` with 0 steps.

---

## 5. Verification Results

1. **Pytest Suite (`apps/mj-engine`):**
   - `test_task_persistence.py`: 14 passed
   - `test_tasks_route.py`: 11 passed
   - `test_proactive.py`: 14 passed
   - Full unit suite: 984+ tests passing
2. **Vitest Suite (`apps/desktop`):**
   - 26 test files, 154 passed (including Cancel, Retry, Dismiss tests)
3. **TypeScript Typecheck:**
   - 0 errors (`tsc --noEmit`)
4. **Desktop Production Build:**
   - Passing cleanly in 2.74s
5. **Playwright E2E Tests:**
   - `e2e/tasks.spec.ts`: 4/4 passing (Resume, Cancel, Retry, Dismiss)
   - `e2e/smoke.spec.ts` & `e2e/orbital.spec.ts`: All passing
