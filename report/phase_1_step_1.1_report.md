# MJ — Phase 1 / Step 1.1 Report
## Core Domain Models

**Date:** 2026-08-28  
**Status:** PHASE 1 / STEP 1.1 — PASS  

---

### 1. Implementation Summary

In Phase 1 / Step 1.1, the strongly typed domain model foundation was established in `apps/mj-engine/mj/domain/` using Pydantic 2 and Python standard enums. This creates the shared, provider-agnostic data contracts for intent understanding, reasoning decisions, tool requests, execution results, multi-step tasks, long-term memory, and human confirmation gating without coupling to persistence or UI logic:

1. **Common Foundation (`mj/domain/common.py`):**
   - Core ID type aliases (`RequestID`, `SessionID`, `ConversationID`, `TaskID`, `StepID`, `CallID`, `MemoryID`, `ConfirmationID`).
   - Timezone-aware UTC timestamp generator (`utc_now()`).
   - `DomainError` model for structured failure representation with `retryable` and `user_action_required` flags.
   - `ExecutionMetadata` for cross-system correlation.

2. **Enumerations (`mj/domain/enums.py`):**
   - Defined `IntentType`, `DecisionType`, `RiskLevel`, `ToolStatus`, `VerificationStatus`, `TaskStatus`, `TaskStepStatus`, `TaskPriority`, `MemoryCategory`, and `ConfirmationStatus`.

3. **Intent & Semantic Entities (`mj/domain/intent.py`):**
   - `Intent` model representing classified user input with bounded interpretation confidence `[0.0 - 1.0]` (explicitly separated from execution permissions) and extracted key-value `entities`.
   - `IntentEntity` model for fine-grained extracted parameters.

4. **Reasoning Decision Contract (`mj/domain/reasoning.py`):**
   - `ReasoningDecision` model capturing intent, goal, required tools, planning flags, risk assessment, confirmation necessity, and verification/failure strategies.

5. **Tool Invocations & Results (`mj/domain/tool.py`):**
   - `ToolCall` representing structured tool execution requests with JSON arguments (strictly excluding raw shell or arbitrary code strings).
   - `ToolResult` representing normalized execution outcomes, payload data, error structures, duration metrics, and post-action `VerificationStatus`.

6. **Task & TaskStep Workflows (`mj/domain/task.py`):**
   - `TaskStep` representing sequential workflow units with status tracking, tool linkage, and retry counters.
   - `Task` representing end-to-end task plans with priority, context, step lists, and lifecycle timestamps.

7. **Structured Long-Term Memory (`mj/domain/memory.py`):**
   - `Memory` model for facts, user preferences, and project context with importance scoring `[0.0 - 1.0]` and expiration support.

8. **Human-in-the-Loop Confirmation Gating (`mj/domain/confirmation.py`):**
   - `ConfirmationRequest` model for gating high-risk actions with plain-language rationales, target resources, and timeout expiration.

---

### 2. Domain Models

```text
┌─────────────────────────────────────────────────────────────┐
│                           Intent                            │
├─────────────────┬─────────────────┬─────────────────────────┤
│ intent_type     │ confidence      │ entities (dict)         │
│ raw_text        │ source          │ created_at              │
└─────────────────┴─────────────────┴─────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────┐
│                      ReasoningDecision                      │
├─────────────────┬─────────────────┬─────────────────────────┤
│ decision_type   │ goal            │ tools_required (list)   │
│ risk_level      │ plan_required   │ confirmation_required   │
│ verification    │ failure_strat   │ confidence              │
└─────────────────┴─────────────────┴─────────────────────────┘
                               │
            ┌──────────────────┴──────────────────┐
            ▼                                     ▼
┌───────────────────────┐             ┌───────────────────────┐
│       ToolCall        │             │         Task          │
├───────────────────────┤             ├───────────────────────┤
│ call_id               │             │ task_id, session_id   │
│ tool_name             │             │ status, priority      │
│ arguments (dict)      │             │ steps (list[TaskStep])│
└───────────┬───────────┘             └───────────┬───────────┘
            │                                     │
            ▼                                     ▼
┌───────────────────────┐             ┌───────────────────────┐
│      ToolResult       │             │       TaskStep        │
├───────────────────────┤             ├───────────────────────┤
│ call_id, tool_name    │             │ step_id, sequence     │
│ status, success       │             │ tool_call, tool_result│
│ data, error           │             │ status, retry_count   │
│ verification_status   │             └───────────────────────┘
└───────────────────────┘
```

---

### 3. Enums

| Enum | Values |
| :--- | :--- |
| **`IntentType`** | `CHAT`, `SYSTEM_ACTION`, `FILE_ACTION`, `BROWSER_ACTION`, `WEB_SEARCH`, `GMAIL_ACTION`, `MEMORY_QUERY`, `MEMORY_UPDATE`, `MULTI_STEP_TASK`, `CANCEL_TASK`, `PAUSE_TASK`, `RESUME_TASK`, `UNKNOWN` |
| **`DecisionType`** | `DIRECT_ANSWER`, `MEMORY_LOOKUP`, `WEB_SEARCH`, `SYSTEM_TOOL`, `BROWSER_TOOL`, `GMAIL_TOOL`, `MULTI_STEP_TASK`, `ASK_CLARIFICATION`, `REFUSE_UNSAFE_ACTION` |
| **`RiskLevel`** | `LOW`, `MEDIUM`, `HIGH` |
| **`ToolStatus`** | `SUCCESS`, `FAILED`, `TIMEOUT`, `DENIED`, `CANCELLED`, `VERIFICATION_FAILED` |
| **`VerificationStatus`** | `NOT_REQUIRED`, `PENDING`, `VERIFIED`, `FAILED`, `UNKNOWN` |
| **`TaskStatus`** | `CREATED`, `PLANNING`, `AWAITING_CONFIRMATION`, `RUNNING`, `PAUSED`, `INTERRUPTED`, `WAITING_USER`, `VERIFYING`, `COMPLETED`, `FAILED`, `CANCELLED` |
| **`TaskStepStatus`** | `PENDING`, `RUNNING`, `AWAITING_CONFIRMATION`, `COMPLETED`, `FAILED`, `SKIPPED`, `CANCELLED` |
| **`TaskPriority`** | `LOW`, `NORMAL`, `HIGH`, `CRITICAL` |
| **`MemoryCategory`** | `PREFERENCE`, `FACT`, `PROJECT_CONTEXT`, `WORKFLOW`, `IMPORTANT_CONTEXT`, `OTHER` |
| **`ConfirmationStatus`** | `PENDING`, `APPROVED`, `REJECTED`, `EXPIRED`, `CANCELLED` |

---

### 4. Directory Tree

```text
apps/mj-engine/mj/domain/
├── __init__.py
├── common.py
├── confirmation.py
├── enums.py
├── intent.py
├── memory.py
├── reasoning.py
├── task.py
└── tool.py
```

---

### 5. Files Created

- `apps/mj-engine/mj/domain/enums.py` — Domain enumerations.
- `apps/mj-engine/mj/domain/common.py` — Common domain types, `DomainError`, and `ExecutionMetadata`.
- `apps/mj-engine/mj/domain/intent.py` — `Intent` and `IntentEntity` models.
- `apps/mj-engine/mj/domain/reasoning.py` — `ReasoningDecision` model.
- `apps/mj-engine/mj/domain/tool.py` — `ToolCall` and `ToolResult` models.
- `apps/mj-engine/mj/domain/task.py` — `Task` and `TaskStep` models.
- `apps/mj-engine/mj/domain/memory.py` — `Memory` model.
- `apps/mj-engine/mj/domain/confirmation.py` — `ConfirmationRequest` model.
- `apps/mj-engine/mj/domain/__init__.py` — Domain package export definitions.
- `apps/mj-engine/mj/tests/unit/test_domain_models.py` — 12 unit tests covering all domain models and validation rules.

---

### 6. Files Modified

None (all Phase 0 backend endpoints and persistence layers remain untouched and backward compatible).

---

### 7. Test Results

| Test Suite / Area | Status | Result Details |
| :--- | :--- | :--- |
| **Domain Model Unit Tests** | **PASS** | 12/12 tests in `test_domain_models.py` |
| **Backend Pytest Suite** | **PASS** | 50/50 tests passed across all unit and integration test suites in 2.27s |
| **Frontend Vitest Suite** | **PASS** | 34/34 tests passed across 7 test suites in 1.52s |
| **TypeScript Validation** | **PASS** | `pnpm typecheck` passed with 0 errors |
| **Desktop Web Build** | **PASS** | `tsc && vite build` built clean in 668ms |
| **Ruff Linter** | **PASS** | All checks passed clean |
| **Phase 0 Regression** | **PASS** | Lifecycles, AI adapter, chat, WebSocket streaming, and persistence all pass |

---

### 8. Compatibility

- **FastAPI Endpoints:** `/health`, `/status`, `/chat`, `/sessions/{id}/messages`, and `/ws` remain completely functional.
- **Persistence Layer:** Relational SQLAlchemy models (`Session`, `Conversation`, `Message`) remain cleanly decoupled from domain DTOs.
- **AI Gateway & Tailscale:** Streaming and inference pipelines unaffected.

---

### 9. Remaining Issues

None.

---

### 10. Phase Status

**PHASE 1 / STEP 1.1 — PASS**
