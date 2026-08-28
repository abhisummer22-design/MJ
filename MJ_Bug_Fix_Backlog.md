# MJ Bug Fix Backlog

This document is the **Single Source of Truth** for all bug tracking, regressions, defects, fixes, retests, and verification history for the **MJ Personal AI Assistant** project.

---

## 📊 Summary Counts

| Status | Count |
| :--- | :--- |
| **OPEN** | 0 |
| **INVESTIGATING** | 0 |
| **FIX IN PROGRESS** | 0 |
| **READY FOR RETEST** | 0 |
| **REOPENED** | 0 |
| **FIXED** | 1 |
| **BLOCKED** | 0 |
| **DUPLICATE** | 0 |
| **WONT FIX** | 0 |
| **TOTAL LOGGED** | **1** |

---

## 📈 Phase Breakdown

### Phase 0 / Foundation & Step 0.7 Persistence
* **Open:** 0
* **Fixed:** 1 (`MJ-BUG-001`)
* **Reopened:** 0
* **Blocked:** 0

### Phase 1 / Core Intelligence
* **Open:** 0
* **Fixed:** 0
* **Reopened:** 0
* **Blocked:** 0

---

## 🐛 Bug Registry

### MJ-BUG-001: Unexpected Old/Repeated Chat Messages Appearing on Startup

* **Bug ID:** `MJ-BUG-001`
* **Bug Title:** Unexpected Old/Repeated Chat Messages Appearing on Startup
* **Module:** Persistence & Client Hydration
* **Sub-Module:** SQLite Storage / Test Fixture Isolation / React History Hydration
* **Phase / Step:** Phase 0 / Step 0.7 & Phase 1
* **Issue Type:** Data Contamination / Stale State Hydration
* **Environment:** Windows 10/11, Desktop UI (React/Vite), FastAPI Backend Engine
* **Steps to Reproduce:**
  1. Run automated pytest test suite (`test_chat.py`, `test_ws.py`).
  2. Launch MJ Desktop UI on `http://localhost:1420`.
  3. Observe chat area rendering repeated test strings (`"Hello MJ"`, `"Fail please"`, `"hlw"`, `"lora"`) despite starting a fresh session.
* **Expected Result:**
  - When starting a clean session with no legitimate conversation history, chat area must show 0 messages and render the clean empty state.
* **Actual Result:**
  - Chat screen rendered 57 old duplicate test messages immediately on startup.
* **Priority:** P0 (Critical)
* **Severity:** S1 (High - Corrupted user experience on startup)
* **Status:** `FIXED`
* **Root Cause:**
  1. Automated test suites (`apps/mj-engine/mj/tests/unit/test_chat.py`, `test_ws.py`, `conftest.py`) initialized backend app instances with `APP_ENV="test"` without explicitly isolating `DATABASE_URL` to an in-memory SQLite database (`:memory:`).
  2. When tests ran against `/chat` and `/ws`, they persisted test user messages (`"Hello MJ"`, `"Fail please"`) directly into the development runtime database [`data/mj.db`](file:///G:/MJ/data/mj.db) under `session_id="default-session"`.
  3. On startup, the desktop client queried `GET /sessions/default-session/messages`, which returned all 57 contaminated test records from [`data/mj.db`](file:///G:/MJ/data/mj.db), hydrating them into the UI.
* **Fix:**
  1. Added automatic Pydantic `model_validator` in [`apps/mj-engine/mj/core/config.py`](file:///G:/MJ/apps/mj-engine/mj/core/config.py) enforcing `DATABASE_URL="sqlite+aiosqlite:///:memory:"` whenever `APP_ENV="test"`.
  2. Configured explicit in-memory test database in [`apps/mj-engine/mj/tests/conftest.py`](file:///G:/MJ/apps/mj-engine/mj/tests/conftest.py), `test_chat.py`, `test_ws.py`, and `test_lifecycle.py`.
  3. Updated [`apps/desktop/src/App.tsx`](file:///G:/MJ/apps/desktop/src/App.tsx) to unconditionally replace Zustand `messages` with `history || []`, ensuring empty server history immediately clears in-memory state.
  4. Purged contaminated test records from [`data/mj.db`](file:///G:/MJ/data/mj.db), restoring database to a clean, empty state with schema intact.
* **Files Changed:**
  - [`apps/mj-engine/mj/core/config.py`](file:///G:/MJ/apps/mj-engine/mj/core/config.py)
  - [`apps/mj-engine/mj/tests/conftest.py`](file:///G:/MJ/apps/mj-engine/mj/tests/conftest.py)
  - [`apps/mj-engine/mj/tests/unit/test_chat.py`](file:///G:/MJ/apps/mj-engine/mj/tests/unit/test_chat.py)
  - [`apps/mj-engine/mj/tests/unit/test_ws.py`](file:///G:/MJ/apps/mj-engine/mj/tests/unit/test_ws.py)
  - [`apps/mj-engine/mj/tests/integration/test_lifecycle.py`](file:///G:/MJ/apps/mj-engine/mj/tests/integration/test_lifecycle.py)
  - [`apps/desktop/src/App.tsx`](file:///G:/MJ/apps/desktop/src/App.tsx)
* **Tests Added/Changed:**
  - [`apps/mj-engine/mj/tests/unit/test_persistence_isolation.py`](file:///G:/MJ/apps/mj-engine/mj/tests/unit/test_persistence_isolation.py) (6 tests: empty conversation, legitimate history, session isolation, server restart, AI failure safety, and runtime DB zero-contamination check).
  - [`apps/desktop/src/test/historyHydration.test.ts`](file:///G:/MJ/apps/desktop/src/test/historyHydration.test.ts) (4 tests: empty conversation, legitimate history, duplicate hydration idempotency, and state reset).
* **Manual Verification:**
  - TEST A (Clean Session): PASS (0 messages, empty-state UI shown).
  - TEST B (Real Message): PASS (1 user + 1 assistant message persisted).
  - TEST C (Restart): PASS (Exact 2 legitimate messages loaded after backend restart).
  - TEST D (Second Empty Session): PASS (0 messages).
  - TEST E (Re-render): PASS (No duplicate messages created).
  - TEST F (Contamination Check): PASS ([`data/mj.db`](file:///G:/MJ/data/mj.db) verified with 0 rows after running all 75 backend tests).
* **Regression Verification:**
  - 75/75 backend pytest tests passed.
  - 38/38 frontend vitest tests passed.
  - TypeScript typechecks clean (0 errors).
  - Desktop production build built cleanly in 775ms.
* **Data Safety:**
  - Legitimate user data deleted: NO.
  - Unknown data deleted: NO.
  - Test data removed: YES (4 test sessions, 4 test conversations, 57 test messages).
* **Fixed By:** Antigravity Pair Programmer
* **Fix Date:** 2026-08-28
* **Verification Date:** 2026-08-28
* **Evidence / Report:** [`report/bugfix_chat_history_startup_report.md`](file:///G:/MJ/report/bugfix_chat_history_startup_report.md)
* **Notes:** Complete database isolation prevents automated tests from ever contaminating the production/development database file in the future.

---
