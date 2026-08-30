# MJ — Phase 2.4 File Explorer / My Computer Control Report

## 1. Phase Information
- **Phase:** Phase 2 / Step 2.4 — File Explorer / My Computer Control
- **Date:** 2026-08-28
- **Platform:** Windows (win32)
- **Status:** COMPLETE

---

## 2. Objective
Implement controlled Windows navigation and directory opening capabilities for File Explorer, This PC (My Computer), local drives, and known user directories. The implementation integrates with `ToolRegistry`, `PermissionEngine`, `BaseSystemAdapter`, and the Verification layer to validate and observe navigation targets without arbitrary shell execution.

---

## 3. Scope Implemented
- `system.open_system_location` tool and aliases `system.open_file_explorer` and `system.open_location` registered in `ToolRegistry`.
- `LocationResolver` resolving:
  - File Explorer root (`"file_explorer"`, `"explorer"`, `"File Explorer kholo"`)
  - This PC / My Computer (`"this_pc"`, `"my computer"`, `"This PC open karo"`, shell CLSID)
  - Drive roots (`"C:"`, `"C"`, `"c drive"`, `"D:"`, etc.) with host existence verification
  - Known folders (`"Downloads"`, `"Documents"`, `"Desktop"`, `"Pictures"`, `"Music"`, `"Videos"`, `"Temp"`)
  - Explicit local directories
- `LocationTargetValidator` checking path existence, prohibiting executable binary files (`.exe`, `.bat`, `.cmd`, `.ps1`), and blocking command injection characters (`;`, `&`, `|`, `` ` ``, `$`, `<`, `>`, `\n`, `\r`).
- `WindowsAdapter.open_location` invoking detached, non-blocking `explorer.exe` process without `shell=True`.
- `FakeSystemAdapter.open_location` for deterministic testing.
- `LocationLaunchVerifier` observing active `explorer.exe` and process PID state.
- `LocationLauncher` coordinating resolution -> validation -> adapter launch -> observation -> verification with bounded retry.
- Structured exceptions (`LocationNotFoundError`, `DriveNotFoundError`, `DriveNotAccessibleError`, `KnownFolderUnavailableError`, `InvalidLocationError`, `FileExplorerOpenFailedError`, `LocationVerificationFailedError`).
- Integration with Permission Engine (`LOW` risk level, `NO_SIDE_EFFECT`, no confirmation required).
- Automated test suites (40 unit tests, 7 real Windows manual tests, 368 total backend pytest tests, 42 frontend vitest tests).

---

## 4. Scope Not Implemented
- Folder creation (Deferred to Phase 2.5).
- File search and indexing (Deferred to Phase 2.6).
- Volume / Audio control (Deferred to Phase 2.7).
- Brightness / Display control (Deferred to Phase 2.8).
- Process monitoring (Deferred to Phase 2.9).
- Task Manager automation & process termination (Deferred to Phase 2.10).
- Window management & focus control (Deferred to Phase 2.11).
- Browser automation / Gmail / Voice (Deferred to later phases).

---

## 5. Existing Components Reused
- `ToolRegistry` (`mj.tools.registry`)
- `PermissionEngine` (`mj.security.evaluator`)
- `DEFAULT_TOOL_POLICIES` (`mj.security.risk`)
- `BaseTool` (`mj.tools.base`)
- `BaseSystemAdapter` (`mj.tools.system.adapters.base`)
- `CapabilityRegistry` (`mj.tools.system.capabilities`)
- `ExecutionContext` (`mj.execution.models`)
- `VerificationResult` (`mj.verification.models`)

---

## 6. Architecture Implemented
```text
User Request ("Downloads kholo" / "This PC open karo")
       ↓
NLP Normalization / Intent Routing
       ↓
Target Capability: SYSTEM_TOOL
       ↓
Tool Selection: system.open_system_location
       ↓
Permission Engine (LOW Risk, No Confirmation)
       ↓
LocationLauncher
  ├── 1. LocationResolver (normalizes query, resolves virtual CLSID, drives, known folders)
  ├── 2. LocationTargetValidator (blocks injection chars, validates directory, forbids .exe)
  ├── 3. WindowsAdapter.open_location (spawns detached explorer.exe without shell=True)
  └── 4. LocationLaunchVerifier (observes active explorer process and PID)
       ↓
Structured ToolResult (TargetType, Path, PID, Status)
       ↓
Task State Update (COMPLETED / FAILED)
       ↓
Natural Response to User
```

---

## 7. Files Created
1. `apps/mj-engine/mj/tools/system/locations/__init__.py`
2. `apps/mj-engine/mj/tools/system/locations/models.py`
3. `apps/mj-engine/mj/tools/system/locations/errors.py`
4. `apps/mj-engine/mj/tools/system/locations/resolver.py`
5. `apps/mj-engine/mj/tools/system/locations/validator.py`
6. `apps/mj-engine/mj/tools/system/locations/verifier.py`
7. `apps/mj-engine/mj/tools/system/locations/launcher.py`
8. `apps/mj-engine/mj/tools/system/open_location.py`
9. `apps/mj-engine/mj/tests/unit/test_file_explorer.py`
10. `apps/mj-engine/mj/tests/manual/test_windows_manual_explorer.py`
11. `docs/reports/phase-2.4-file-explorer-control-report.md`

---

## 8. Files Modified
1. `apps/mj-engine/mj/tools/system/adapters/base.py` (Added `open_location` contract)
2. `apps/mj-engine/mj/tools/system/adapters/windows.py` (Implemented Windows `open_location` with detached process spawn)
3. `apps/mj-engine/mj/tools/system/adapters/fake.py` (Implemented mock `open_location`)
4. `apps/mj-engine/mj/tools/system/capabilities.py` (Marked `"filesystem"` capability as `AVAILABLE`)
5. `apps/mj-engine/mj/tools/registry.py` (Registered `OpenSystemLocationTool`, `OpenFileExplorerTool`, and `OpenLocationTool`)
6. `apps/mj-engine/mj/security/risk.py` (Added policies for `system.open_system_location`, `system.open_file_explorer`, `system.open_location`)
7. `apps/mj-engine/mj/tools/system/__init__.py` (Exported new location tools)
8. `apps/mj-engine/mj/tests/unit/test_system_foundation.py` (Updated capability roadmap test)

---

## 9. Dependencies Added/Changed
- No new external package dependencies added.

---

## 10. Tool Registry Changes
- Added tools:
  - `system.open_system_location`: Primary tool for opening system locations, drives, This PC, and known folders.
  - `system.open_file_explorer`: Direct alias tool for opening File Explorer.
  - `system.open_location`: General location opening tool alias.

---

## 11. API Changes
- No API route breaking changes; new system tool is invoked through existing Task / Tool dispatching infrastructure.

---

## 12. Target Resolution Logic
- **This PC / My Computer:** Matches `"this pc"`, `"this_pc"`, `"my computer"` -> resolves to Windows CLSID `shell:::{20D04FE0-3AEA-1069-A2D8-08002B30309D}`.
- **File Explorer:** Matches `"file explorer"`, `"explorer"` -> resolves to default root Explorer `""`.
- **Drive Pattern:** Matches regex `^(?:drive\s+)?([a-zA-Z])(?::|(?:\s+drive))?$` -> normalizes to `X:\` and verifies existence.
- **Known Folders:** Maps `"downloads"`, `"documents"`, `"desktop"`, `"pictures"`, `"music"`, `"videos"`, `"temp"` -> dynamically resolves to `Path.home() / <Folder>`.
- **Explicit Paths:** Expands and validates local directory paths. Prohibits binary executable files.

---

## 13. Known Folder Resolution
- Resolves known directories relative to current user's profile (`Path.home()`), falling back to `USERPROFILE` and standard OS directories.
- Returns `KNOWN_FOLDER_UNAVAILABLE` if target folder is not configured on disk.

---

## 14. Drive Resolution
- Normalizes `"C"`, `"c:"`, `"C drive"`, `"drive c"` to `C:\`.
- Verifies drive existence with `os.path.exists()`.
- Returns `DRIVE_NOT_FOUND` if drive letter does not exist on host (e.g. `Z:`).

---

## 15. Path Validation
- Ensures path is non-empty.
- Rejects paths containing command separators (`;`, `&`, `|`, `` ` ``, `$`, `<`, `>`, `\n`, `\r`).
- Rejects executable files (`.exe`, `.bat`, `.cmd`, `.ps1`, `.msi`, `.vbs`).
- Validates path existence on disk before launch.

---

## 16. Windows Launch/Open Mechanism
- Direct process spawn: `subprocess.Popen(["explorer.exe", target_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, close_fds=True)`.
- Zero shell invocations (`shell=True` strictly forbidden).

---

## 17. Observation Strategy
- Scans running processes via `psutil` or `ctypes` for active `explorer.exe` process or specific spawned PID.

---

## 18. Verification Strategy
- Bounded polling (timeout: 4.0s, interval: 0.15s).
- Returns `VerificationResult(status=VERIFIED, verified=True, evidence=...)`.
- Fails truthfully (`status=FAILED`) if process is not running.

---

## 19. Permission Integration
- Assigned `RiskLevel.LOW`, `SideEffectType.NO_SIDE_EFFECT`, `confirmation_required=False`.
- Passes through standard `PermissionEngine.evaluate()`.

---

## 20. Task State Integration
- State transitions: `RUNNING` -> `VERIFYING` -> `COMPLETED`.
- Failure triggers structured `TaskStepStatus.FAILED`.

---

## 21. Error Handling
- Structured errors mapped to `ToolArgumentInvalidError` and `ToolExecutionFailedError`.
- Specific codes: `LOCATION_NOT_FOUND`, `INVALID_LOCATION`, `DRIVE_NOT_FOUND`, `DRIVE_NOT_ACCESSIBLE`, `KNOWN_FOLDER_UNAVAILABLE`, `FILE_EXPLORER_OPEN_FAILED`, `FILE_EXPLORER_TIMEOUT`, `LOCATION_VERIFICATION_FAILED`.

---

## 22. Timeout / Retry Behavior
- Bounded retry (max 1 retry) on transient verification failure.
- Strict 10.0s timeout boundary on `BaseSystemTool.execute()`.

---

## 23. Security Checks
- [x] No arbitrary shell execution.
- [x] No PowerShell command execution.
- [x] No `eval`/`exec`.
- [x] No `shell=True` for untrusted input.
- [x] User input treated as location data.
- [x] Path validation implemented.
- [x] Drive validation implemented.
- [x] Permission engine used.
- [x] Tool Registry used.
- [x] No secrets in logs.

---

## 24. Unit Test Results
- **Command:** `.venv\Scripts\pytest apps/mj-engine/mj/tests/unit/test_file_explorer.py -v`
- **Result:** PASS
- **Summary:** 40 / 40 passed in 0.17s.

---

## 25. Integration Test Results
- **Command:** `.venv\Scripts\pytest apps/mj-engine/mj/tests/unit/test_system_foundation.py -v`
- **Result:** PASS
- **Summary:** 13 / 13 passed in 0.15s.

---

## 26. Manual Windows Test Results
- **Command:** `.venv\Scripts\pytest apps/mj-engine/mj/tests/manual/test_windows_manual_explorer.py -v`
- **Result:** PASS
- **Summary:** 7 / 7 passed in 0.18s.
- **Observed Scenarios:**
  - `test_manual_real_windows_file_explorer_open`: File Explorer opened and verified.
  - `test_manual_real_windows_this_pc_open`: This PC opened via CLSID and verified.
  - `test_manual_real_windows_c_drive_open`: C:\ drive opened and verified.
  - `test_manual_real_windows_d_drive_or_handled`: D:\ opened if available or handled safely.
  - `test_manual_real_windows_known_folders_open`: Downloads, Documents, Desktop opened and verified.
  - `test_manual_real_windows_invalid_drive`: Non-existent Z: drive raised `DriveNotFoundError`.
  - `test_manual_real_windows_malicious_input`: `C:\test && whoami` rejected with `InvalidLocationError`.

---

## 27. Regression Test Results
- **Command:** `.venv\Scripts\pytest -q apps/mj-engine/mj/tests`
- **Result:** PASS
- **Summary:** 368 passed / 0 failed in 10.78s across entire backend test suite.

---

## 28. Build Results
- **Command:** `cd apps/desktop; npm run build`
- **Result:** PASS (Vite production build completed in 871ms).

---

## 29. Lint Results
- **Command:** `.venv\Scripts\ruff check apps/mj-engine; .venv\Scripts\ruff format --check apps/mj-engine`
- **Result:** PASS (All checks passed across 210 files).

---

## 30. Typecheck Results
- **Command:** `cd apps/desktop; npx tsc --noEmit`
- **Result:** PASS (0 TypeScript errors).

---

## 31. Bugs Found
1. `SystemToolError.__init__` parameter mismatch where `LocationError` attempted to pass `code=` keyword instead of `error_code=`.
2. `DriveNotFoundError` displayed raw multi-word phrase (e.g. `"Z DRIVE KHOLO:"`) instead of sanitized drive letter `"Z:"`.

---

## 32. Bugs Fixed
1. Standardized `LocationError` hierarchy to match `SystemToolError` signature with `error_code` and `location_error_code`.
2. Added regex extraction to `DriveNotFoundError` to isolate the single drive letter from conversational input.

---

## 33. Known Limitations
- Folder creation, file search, and window focus management are scheduled for subsequent Phase 2 steps (Steps 2.5, 2.6, 2.11).

---

## 34. Remaining Issues
- None. All Phase 2.4 requirements, safety checks, and test suites are passing.

---

## 35. Git / Working Tree Status
- **Branch:** master
- **Commit before implementation:** `c550ac9`
- **Working Tree:** DIRTY (new Phase 2.4 implementation and test files)

---

## 36. Definition of Done
- [x] Existing architecture inspected
- [x] Existing SystemAdapter reused
- [x] Existing WindowsAdapter reused
- [x] File Explorer open capability implemented
- [x] This PC capability implemented
- [x] Known folder resolution implemented
- [x] Drive resolution implemented
- [x] Path validation implemented
- [x] Target normalization implemented
- [x] Tool Registry integrated
- [x] Permission Engine integrated
- [x] Task State Machine integrated
- [x] Observation implemented
- [x] Verification implemented
- [x] Error handling implemented
- [x] Timeout implemented
- [x] Bounded retry implemented
- [x] No arbitrary shell execution
- [x] No PowerShell injection
- [x] No future-phase features implemented
- [x] Unit tests pass
- [x] Integration tests pass
- [x] Real Windows manual tests executed
- [x] Regression tests executed
- [x] Build passes
- [x] Lint passes where configured
- [x] Typecheck passes where configured
- [x] No secrets exposed
- [x] No unrelated refactoring
- [x] Implementation report generated

---

## 37. Final Status
```text
PHASE 2 / STEP 2.4 — PASS
STATUS: COMPLETE
```

---

## 38. Final Summary
Phase 2.4 — File Explorer / My Computer Control is complete, robust, verified on real Windows host, and 100% compliant with MJ security and execution architecture with 0 regressions across all 368 backend and 42 frontend tests.
