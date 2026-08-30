# Phase 2.12 — Overwrite Safety Hardening Report

**Author:** MJ Core System Team  
**Date:** 2026-08-30  
**Phase:** Phase 2.12 — Controlled File Operations (Overwrite Safety Hardening)  
**Capability Identifier:** `system.file_operations`  
**Status:** HARDENED & FULLY VERIFIED ✅  

---

## 1. Executive Summary

This targeted security hardening ensures that the MJ AI/LLM engine can **NEVER** freely generate or silently use `force=True` to overwrite an existing destination file. The existing Phase 2.12 Controlled File Operations functionality remains fully intact. The sole change is that destination collisions now require explicit human user approval via the existing `ConfirmationService` before any overwrite can proceed.

---

## 2. Threat Model

### Before Hardening
```
LLM generates: {"operation": "copy", "source": "A.txt", "destination": "B.txt", "force": true}
                                                                                    ^^^^
                                            This raw flag was passed directly to FileOperationService
                                            → Silent overwrite of B.txt without user knowledge
```

### After Hardening
```
LLM generates: {"operation": "copy", "source": "A.txt", "destination": "B.txt", "force": true}
                                                                                    ^^^^
                        force=True treated ONLY as overwrite_requested (intent signal)
                        ↓
                   PermissionEngine detects B.txt exists on disk
                        ↓
                   REQUIRE_CONFIRMATION → AgentLoop creates ConfirmationItem
                        ↓
                   User sees: "B.txt already exists. Overwrite? [Approve / Reject]"
                        ↓
                   On Approve: ExecutionContext.overwrite_authorized = True → Overwrite proceeds
                   On Reject:  Task cancelled, B.txt untouched
```

---

## 3. Architecture Changes

### 3.1 Execution Context (`mj/execution/models.py`)
- Added `confirmation_id: str | None = Field(default=None)` — binds execution to a specific approved confirmation.
- Added `overwrite_authorized: bool = Field(default=False)` — backend-only authorization flag, never settable by LLM.

### 3.2 File Operation Schemas (`mj/tools/system/files/models.py`)
- `FileOperationArgs.force: bool = Field(default=False)` — documented as request intent only.
- `FileOperationArgs.overwrite_authorized: bool = Field(default=False)` — backend authorization.
- `FileOperationResultData.overwritten: bool = Field(default=False)` — tracks whether destination was replaced.

### 3.3 Validator (`mj/tools/system/files/validator.py`)
- `validate_operation(overwrite_authorized: bool = False)` — destination collision raises `DestinationAlreadyExistsError` unless `overwrite_authorized=True`.
- `PROTECTED_SYSTEM_TREES` — recursive tree protection for `C:\Windows`, `C:\Program Files`, etc. without blocking user-space paths like `%TEMP%`.
- Directory collisions always rejected (no silent directory merging).

### 3.4 Service (`mj/tools/system/files/service.py`)
- `execute_action(overwrite_authorized: bool = False)` — accepts backend authorization.
- TOCTOU revalidation immediately before provider dispatch: re-checks source existence and destination existence.
- Sets `result.overwritten = True` when destination was replaced.

### 3.5 Tool (`mj/tools/system/file_operations.py`)
- `FileOperationsTool.execute` extracts `overwrite_authorized = bool(context.overwrite_authorized)`.
- Raw model-generated `force=True` is **completely ignored** — `force=False` is always passed to service.

### 3.6 Security Policy (`mj/security/risk.py`, `mj/security/policies.py`)
- Added `system.file_overwrite` policy: `RiskLevel.HIGH`, `IRREVERSIBLE_SIDE_EFFECT`, `confirmation_required=True`.
- `assess_tool_risk` escalates file operations with overwrite/replace keywords to `RiskLevel.HIGH`.
- `SecurityPolicyEvaluator.evaluate` detects destination collisions and returns `REQUIRE_CONFIRMATION`.

### 3.7 Confirmation Binding (`mj/security/confirmation.py`)
- `validate_confirmation_binding` validates exact match on:
  - `task_id`
  - `tool_name`
  - `target`
  - `operation`, `source`, `destination` arguments
- Rejects authorization if source or destination was modified after confirmation was issued.
- Rejects expired or non-approved confirmations.

### 3.8 Orchestrator (`mj/execution/orchestrator.py`)
- `ActionOrchestrator.execute_step` sets `context.confirmation_id` and `context.overwrite_authorized = True` only when authorized by an approved confirmation.

### 3.9 Agent Loop (`mj/agent/loop.py`)
- Improved target resolution for file operations (destination/target/source/path/application).
- Persists confirmation to database with logging on failure (no silent `except: pass`).

### 3.10 Reasoning Analyzer (`mj/reasoning/analyzer.py`)
- Added `FILE_OPERATIONS_PATTERNS` to classify rename, copy, move, delete (English + Hindi) as `DecisionType.SYSTEM_TOOL` with `plan_required=True`.

---

## 4. Authorization Chain

```
User Request (NLP)
    ↓
AgentController._resolve_tool_and_args
    ↓
ReasoningEngine → DeterministicAnalyzer (SYSTEM_TOOL, plan_required=True)
    ↓
DecisionRouter → TargetCapability.FILESYSTEM
    ↓
AgentLoop.run_task
    ↓
PermissionEngine.evaluate(PermissionEvaluationInput)
    ↓
SecurityPolicyEvaluator.evaluate → detects dest_path.exists()
    ↓  (no approved confirmation)
REQUIRE_CONFIRMATION → ConfirmationService.request_confirmation(...)
    ↓
AgentStatus.WAITING_CONFIRMATION → User prompt
    ↓  (user approves)
ConfirmationService.approve_confirmation(conf_id)
    ↓
PermissionEngine.evaluate (with existing_confirmation) → ALLOW
    ↓
ActionOrchestrator.execute_step → context.overwrite_authorized = True
    ↓
FileOperationsTool.execute → force=False, overwrite_authorized=True
    ↓
FileOperationService.execute_action → TOCTOU revalidation → provider dispatch
    ↓
Real Windows Filesystem → destination overwritten → result.overwritten = True
```

---

## 5. Test Suite Results

### 5.1 Unit Tests (`test_file_operations_overwrite_hardening.py`) — 16/16 PASSED

| # | Test | Status |
|---|------|--------|
| 1 | `test_force_flag_default_is_false` | ✅ PASS |
| 2 | `test_llm_generated_force_true_does_not_authorize_overwrite` | ✅ PASS |
| 3 | `test_backend_overwrite_authorized_flag_allows_overwrite` | ✅ PASS |
| 4 | `test_permission_engine_detects_collision_and_requires_confirmation` | ✅ PASS |
| 5 | `test_permission_engine_allows_when_no_collision` | ✅ PASS |
| 6 | `test_confirmation_binding_valid` | ✅ PASS |
| 7 | `test_confirmation_binding_rejected_when_not_approved` | ✅ PASS |
| 8 | `test_confirmation_binding_rejected_when_expired` | ✅ PASS |
| 9 | `test_confirmation_binding_destination_change_protection` | ✅ PASS |
| 10 | `test_confirmation_binding_source_change_protection` | ✅ PASS |
| 11 | `test_confirmation_binding_operation_change_protection` | ✅ PASS |
| 12 | `test_rename_overwrite_lifecycle` | ✅ PASS |
| 13 | `test_move_overwrite_lifecycle` | ✅ PASS |
| 14 | `test_directory_collision_rejected_even_with_overwrite_authorized` | ✅ PASS |
| 15 | `test_protected_path_blocked_even_with_overwrite_authorized` | ✅ PASS |
| 16 | `test_delete_safety_remains_unchanged` | ✅ PASS |

### 5.2 Integration Tests (`test_file_operations_overwrite_integration.py`) — 2/2 PASSED

| # | Test | Status |
|---|------|--------|
| 1 | `test_agent_controller_collision_requires_confirmation_and_blocks_unauthorized_overwrite` | ✅ PASS |
| 2 | `test_agent_controller_collision_user_rejection_leaves_disk_untouched` | ✅ PASS |

### 5.3 Real Windows Manual Tests (`test_windows_manual_file_operations_overwrite.py`) — 3/3 PASSED

| # | Test | Status |
|---|------|--------|
| 1 | `test_real_windows_copy_overwrite` (`%TEMP%\MJ_FileOps_Overwrite_Test\`) | ✅ PASS |
| 2 | `test_real_windows_rename_overwrite` | ✅ PASS |
| 3 | `test_real_windows_move_overwrite` | ✅ PASS |

### 5.4 Search → Overwrite E2E (`test_search_to_overwrite_e2e.py`) — 1/1 PASSED

| # | Test | Status |
|---|------|--------|
| 1 | `test_search_to_overwrite_e2e_lifecycle` | ✅ PASS |

### 5.5 Full Repository Regression — 728 PASSED, 8 SKIPPED, 0 FAILED

No regressions introduced. All existing Phase 1 through Phase 2.11 tests continue to pass.

---

## 6. Ruff Lint Status

All modified files pass `ruff check` with zero errors.

---

## 7. Files Modified

| File | Change |
|------|--------|
| `mj/execution/models.py` | Added `confirmation_id`, `overwrite_authorized` to `ExecutionContext` |
| `mj/tools/system/files/models.py` | Added `overwrite_authorized` to args, `overwritten` to result |
| `mj/tools/system/files/validator.py` | `PROTECTED_SYSTEM_TREES`, directory collision rejection, `overwrite_authorized` param |
| `mj/tools/system/files/service.py` | `overwrite_authorized` handling, TOCTOU revalidation |
| `mj/tools/system/file_operations.py` | Bound tool execution to `context.overwrite_authorized`, ignore raw `force` |
| `mj/security/risk.py` | `system.file_overwrite` policy, dynamic overwrite risk escalation |
| `mj/security/policies.py` | Destination collision confirmation gate |
| `mj/security/confirmation.py` | Operation/source/destination binding checks |
| `mj/execution/orchestrator.py` | Propagated `confirmation_id` and `overwrite_authorized` |
| `mj/agent/loop.py` | Improved target resolution, confirmation persistence logging |
| `mj/agent/controller.py` | Fixed regex parsing for `copy/rename/move file X to Y` |
| `mj/reasoning/analyzer.py` | Added `FILE_OPERATIONS_PATTERNS` |
| `mj/tools/system/adapters/windows.py` | Passed `overwrite_authorized` in `file_operations` |

## 8. Files Created

| File | Purpose |
|------|---------|
| `mj/tests/unit/test_file_operations_overwrite_hardening.py` | 16 unit tests for overwrite hardening |
| `mj/tests/integration/test_file_operations_overwrite_integration.py` | 2 integration tests for AgentController collision gating |
| `mj/tests/manual/test_windows_manual_file_operations_overwrite.py` | 3 real Windows filesystem overwrite tests |
| `mj/tests/e2e/test_search_to_overwrite_e2e.py` | 1 search-to-overwrite E2E lifecycle test |

---

## 9. Delivery Checklist

- [x] `force=True` from LLM/model is NEVER treated as overwrite authorization.
- [x] Destination collision triggers `REQUIRE_CONFIRMATION` with `RiskLevel.HIGH`.
- [x] `ConfirmationService` persists structured confirmation with operation/source/destination binding.
- [x] User approval required before any overwrite proceeds.
- [x] User rejection leaves filesystem completely untouched.
- [x] Directory collisions always rejected (no silent merging).
- [x] Protected OS paths remain blocked even with overwrite authorization.
- [x] TOCTOU revalidation before provider dispatch.
- [x] Confirmation binding validates task_id, tool_name, target, operation, source, destination.
- [x] Expired and non-approved confirmations rejected.
- [x] Delete operation safety model unchanged (still uses high-risk confirmation, no overwrite concept).
- [x] 16 unit tests PASSED.
- [x] 2 integration tests PASSED.
- [x] 3 real Windows manual tests PASSED.
- [x] 1 search-to-overwrite E2E test PASSED.
- [x] 728 full regression tests PASSED (0 failures).
- [x] Ruff lint clean on all modified files.
- [x] Standalone hardening report generated.
- [x] Phase 2.12 file operations report updated with hardening section.
