# MJ — Phase 1 / Step 1.3 Report
## Human Interaction & Conversational Context Engine

**Date:** 2026-08-28  
**Status:** PHASE 1 / STEP 1.3 — PASS  

---

### 1. Implementation Summary

In Phase 1 / Step 1.3, the Conversational Context Engine was built under `apps/mj-engine/mj/context/`. This establishes continuous dialogue state tracking, anaphoric and demonstrative reference resolution (e.g. `"usme"`, `"usko"`, `"pehla wala"`), active subject and application tracking, user correction handling, and bounded turn window management without coupling to remote AI or execution layers:

1. **Context Models (`mj/context/models.py`):**
   - `ConversationContext`: Holds session ID, active subject, active application (`Chrome`, `Notepad`, etc.), active website (`YouTube`), active object / search query, recent dialogue turns, references, and recent actions.
   - `DialogueTurn`: Records turn index, user utterance (`NormalizedInput`), assistant response, and active subject state.
   - `ContextReference`: Captures detected reference pronouns/ordinals, target candidates, resolved targets, and confidence.
   - `ActionRecord`: Lightweight historical conversational action notes.

2. **Policy Configuration (`mj/context/policy.py`):**
   - Configured `CONTEXT_MAX_TURNS` (10), `CONTEXT_MAX_ACTIONS` (10), and `CONTEXT_MAX_REFERENCES` (10).
   - Defined lexical reference trigger sets (`CONTAINER_REFERENCES`, `OBJECT_REFERENCES`, `ORDINAL_REFERENCES`) and `CORRECTION_MARKERS`.

3. **Reference Resolver (`mj/context/resolver.py`):**
   - `ReferenceResolver` scans input for reference phrases and resolves targets against active conversational context:
     - Container references (`"usme"`, `"isme"`) resolve to active application or website.
     - Object references (`"usko"`, `"it"`) resolve to current active subject, or mark as `AMBIGUOUS` with candidate list when multiple open subjects conflict (zero guessing).
     - Ordinal references (`"pehla wala"`, `"first one"`) resolve to the primary search target / active object.

4. **Turn Tracker & Correction Engine (`mj/context/tracker.py`):**
   - `TurnTracker` extracts application mentions, website targets, and search queries.
   - Detects user corrections (e.g., `"Nahi, Edge kholo"`) and supersedes previous active state with the user's latest explicit preference.

5. **Context Manager (`mj/context/manager.py`):**
   - `ContextManager` provides an in-memory session context registry with bounded window pruners and full lifecycle management (`record_user_turn`, `record_assistant_turn`, `clear_context`).

---

### 2. Context Architecture

```text
User Input
      ↓
NLP Normalization (Step 1.2)
      ↓
Conversational Context Engine (Step 1.3)
 ├── TurnTracker (Extracts Subject / Application / Search Targets / Corrections)
 ├── ReferenceResolver (Resolves 'usme', 'usko', 'pehla wala' or flags AMBIGUOUS)
 └── ConversationContext State
      ├── Active Subject (e.g. 'Chrome', 'YouTube')
      ├── Active Application (e.g. 'Chrome', 'Edge')
      ├── Active Website (e.g. 'YouTube')
      ├── Active Object (e.g. 'Arijit Singh')
      ├── Recent Turns (Bounded to last 10)
      ├── Recent References
      └── Recent Actions
      ↓
Future Entity / Reasoning / Decision Layers
```

---

### 3. Reference Resolution Examples

| User Input | Context State | Reference Detected | Resolution Outcome | Resolved Target / Candidates |
| :--- | :--- | :--- | :--- | :--- |
| **"Chrome kholo"** | `active_app = None` | None | `UNRESOLVED` | Context sets `active_app = "Chrome"`, `active_subject = "Chrome"` |
| **"Usme YouTube kholo"** | `active_app = "Chrome"` | `"usme"` | `RESOLVED` (0.95 conf) | Target: `"Chrome"` (Context updates `active_site = "YouTube"`) |
| **"Arijit Singh search karo"**| `active_site = "YouTube"` | None | `UNRESOLVED` | Context updates `active_object = "Arijit Singh"` |
| **"Pehla wala chalao"** | `active_object = "Arijit Singh"` | `"pehla wala"` | `RESOLVED` (0.95 conf) | Target: `"Arijit Singh"` |
| **"Usko band karo"** | `candidates = ["Chrome", "Notepad"]` | `"usko"` | `AMBIGUOUS` (0.50 conf) | Candidates: `["Chrome", "Notepad"]` (No random guessing) |
| **"Nahi, Edge kholo"** | `active_app = "Chrome"` | None | `RESOLVED` (Correction) | Context replaces `active_app = "Edge"`, `active_subject = "Edge"` |

---

### 4. Files Created

- `apps/mj-engine/mj/context/models.py` — `ConversationContext`, `DialogueTurn`, `ContextReference`, `ActionRecord`.
- `apps/mj-engine/mj/context/policy.py` — Context window size limits and reference trigger lexicons.
- `apps/mj-engine/mj/context/resolver.py` — `ReferenceResolver` implementation.
- `apps/mj-engine/mj/context/tracker.py` — `TurnTracker` and user correction handler.
- `apps/mj-engine/mj/context/manager.py` — `ContextManager` session orchestrator.
- `apps/mj-engine/mj/context/__init__.py` — Package export definitions.
- `apps/mj-engine/mj/tests/unit/test_context.py` — 7 comprehensive unit tests.

---

### 5. Files Modified

None (all Phase 0 backend endpoints, WebSocket, and Phase 1 models remain backward compatible).

---

### 6. Test Results

| Test Suite / Area | Status | Result Details |
| :--- | :--- | :--- |
| **Context Unit Tests** | **PASS** | 7/7 tests in `test_context.py` (Creation, Turns, References, Ambiguity, Corrections, Limits, Clear) |
| **Backend Pytest Suite** | **PASS** | 69/69 tests passed across all unit and integration test suites in 1.92s |
| **Frontend Vitest Suite** | **PASS** | 34/34 tests passed across 7 test suites in 1.35s |
| **TypeScript Validation** | **PASS** | `pnpm typecheck` passed with 0 errors |
| **Desktop Production Build** | **PASS** | `tsc && vite build` built clean in 627ms |
| **Ruff Linter** | **PASS** | All checks passed clean |

---

### 7. Regression Status

- **Phase 0 (Steps 0.1 – 0.7):** **PASS**
- **Phase 1 / Step 1.1:** **PASS**
- **Phase 1 / Step 1.2:** **PASS**

---

### 8. Remaining Issues

None.

---

### 9. Phase Status

**PHASE 1 / STEP 1.3 — PASS**
