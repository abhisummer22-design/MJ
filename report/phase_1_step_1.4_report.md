# MJ — Phase 1 / Step 1.4 Report
## Entity Extraction & Reference Resolution

**Date:** 2026-08-28  
**Status:** PHASE 1 / STEP 1.4 — PASS  

---

### 1. Implementation Summary

In Phase 1 / Step 1.4, a deterministic, provider-independent Entity Extraction and Reference Resolution layer was built in `apps/mj-engine/mj/entities/`. This system extracts concrete typed entities from normalized user utterances, resolves contextual anaphora/pronouns to active conversation objects, preserves ambiguity when conflicts arise, and bundles everything into a strongly typed `ResolvedRequest` DTO ready for downstream reasoning:

1. **Entity Domain Model (`mj/entities/models.py`):**
   - `Entity`: Typed entity DTO holding `entity_type`, `value`, `normalized_value`, `source_text`, `confidence`, character positions, and supplementary structured attributes.
   - `ResolvedRequest`: Bundles `normalized_input`, `entities`, `references`, `resolved_entities`, `unresolved_items`, `ambiguous_items`, and overall understanding confidence.
   - `EntityType` Enum: Defines 19 typed categories (`APPLICATION`, `WEBSITE`, `FILE`, `FOLDER`, `PATH`, `SEARCH_QUERY`, `EMAIL_RECIPIENT`, `EMAIL_SUBJECT`, `PERSON`, `PERCENTAGE`, `NUMBER`, `DATE`, `TIME`, `DURATION`, etc.).

2. **Entity Normalizer (`mj/entities/normalizer.py`):**
   - Implemented `EntityNormalizer` standardizing application aliases (`"taskmgr"` -> `"Task Manager"`, `"calc"` -> `"Calculator"`, `"chrome"` -> `"Chrome"`), domain URLs (`"www.youtube.com"` -> `"YouTube"`), folders (`"downloads"` -> `"Downloads"`), and percentages (`"30%"` -> `(30, "30%")`).

3. **Entity Extractor (`mj/entities/extractor.py`):**
   - Implemented `EntityExtractor` using deterministic regex and lexical rules to extract applications, websites, files, paths, folder creation targets, percentages, numbers, search queries, people, email addresses, dates, times, and durations.

4. **Reference-to-Entity Resolver (`mj/entities/resolver.py`):**
   - Implemented `EntityReferenceResolver` binding contextual references (`"usme"`, `"usko"`, `"pehla wala"`) to concrete, typed `Entity` objects or flagging `AMBIGUOUS` with candidate lists when multiple subjects conflict.

5. **Entity Service Orchestrator (`mj/entities/service.py`):**
   - `EntityService` provides a unified `resolve_request()` interface combining direct extraction and reference resolution into `ResolvedRequest`.

---

### 2. Entity Architecture

```text
User Input
      ↓
NLP Normalization (Step 1.2)
      ↓
Conversational Context (Step 1.3)
      ↓
Entity Extraction (Step 1.4: Direct regex/lexical extract)
      ↓
Reference Resolution (Step 1.4: Bind 'usme'/'usko'/'pehla' to context)
      ↓
ResolvedRequest (DTO contract with direct & resolved entities)
      ↓
Future Reasoning & Decision Layers (Step 1.5 - 1.7)
```

---

### 3. Implemented Entity Types

- `APPLICATION` — Software applications (e.g. Chrome, Notepad, Edge, Task Manager, Calculator, VSCode)
- `WEBSITE` — Web services and domains (e.g. YouTube, Google, GitHub, Reddit)
- `FILE` — Specific files (e.g. `report.pdf`, `notes.txt`)
- `FOLDER` — Directory names (e.g. `MJ`, `Projects`)
- `PATH` — Filesystem locations (e.g. `Downloads`, `C:\Users\...`)
- `SEARCH_QUERY` — Search query strings (e.g. `Arijit Singh`)
- `EMAIL_RECIPIENT` — Target email addresses (e.g. `rahul@example.com`)
- `EMAIL_SUBJECT` — Email subject line candidates
- `EMAIL_ID` — Referenced email identifiers
- `SONG` / `VIDEO` — Media items
- `PERSON` — Names of individuals (e.g. `Rahul`)
- `LOCATION` — Places or spatial markers
- `NUMBER` — Numeric values (e.g. `50`)
- `PERCENTAGE` — Relative percentages (e.g. `30%`)
- `DATE` — Calendar markers (e.g. `aaj`, `kal`, `today`)
- `TIME` — Time markers (e.g. `5 baje`, `10:00 AM`)
- `DURATION` — Time spans (e.g. `10 minute`, `2 hours`)
- `OTHER` — Fallback entity type

---

### 4. Entity Extraction Examples

| User Input | Extracted Entities | Entity Type | Normalized Value |
| :--- | :--- | :--- | :--- |
| **"Downloads mein MJ folder bana do"** | `Downloads`<br>`MJ` | `PATH`<br>`FOLDER` | `"Downloads"`<br>`"MJ"` |
| **"Chrome kholo"** | `Chrome` | `APPLICATION` | `"Chrome"` |
| **"YouTube par Arijit Singh search karo"** | `YouTube`<br>`Arijit Singh` | `WEBSITE`<br>`SEARCH_QUERY` | `"YouTube"`<br>`"Arijit Singh"` |
| **"Volume 30% karo"** | `30%` | `PERCENTAGE` | `"30%"` (value: 30) |
| **"Rahul ko mail bhejo"** | `Rahul` | `PERSON` | `"Rahul"` |
| **"rahul@example.com ko mail bhejo"** | `rahul@example.com` | `EMAIL_RECIPIENT` | `"rahul@example.com"` |
| **"report.pdf kholo"** | `report.pdf` | `FILE` | `"report.pdf"` |

---

### 5. Reference Resolution Examples

| Context State | User Utterance | Reference | Status | Resolved Target Entity |
| :--- | :--- | :--- | :--- | :--- |
| `active_app = "Chrome"` | **"Usme YouTube kholo"** | `"usme"` | `RESOLVED` | `APPLICATION: Chrome` |
| `active_obj = "Downloads"` | **"Usme MJ folder banao"** | `"usme"` | `RESOLVED` | `PATH: Downloads` |
| `candidates = ["Chrome", "Notepad"]` | **"Usko band karo"** | `"usko"` | `AMBIGUOUS` | Candidates: `["Chrome", "Notepad"]` |
| `active_obj = "Arijit Singh"` | **"Pehla wala chalao"** | `"pehla wala"` | `RESOLVED` | `SEARCH_QUERY: Arijit Singh` |
| `active_obj = None` | **"Pehla wala chalao"** | `"pehla wala"` | `NOT_FOUND` | Added to `unresolved_items` |

---

### 6. Files Created

- `apps/mj-engine/mj/entities/models.py` — `Entity`, `EntityType`, `ResolvedRequest`.
- `apps/mj-engine/mj/entities/normalizer.py` — `EntityNormalizer`.
- `apps/mj-engine/mj/entities/extractor.py` — `EntityExtractor`.
- `apps/mj-engine/mj/entities/resolver.py` — `EntityReferenceResolver`.
- `apps/mj-engine/mj/entities/service.py` — `EntityService` orchestrator.
- `apps/mj-engine/mj/entities/__init__.py` — Module exports.
- `apps/mj-engine/mj/tests/unit/test_entities.py` — 12 unit tests.

---

### 7. Files Modified

None (all Phase 0, NLP, Context, and persistence layers remain backward-compatible).

---

### 8. Test Results

| Test Suite / Area | Status | Result Details |
| :--- | :--- | :--- |
| **Entity Extraction Tests** | **PASS** | 6 direct extraction tests in `test_entities.py` |
| **Reference Resolution Tests** | **PASS** | 4 contextual resolution tests in `test_entities.py` |
| **Ambiguity & Negative Tests** | **PASS** | 2 negative/serialization tests in `test_entities.py` |
| **Backend Pytest Suite** | **PASS** | 87/87 tests passed across all unit and integration test suites in 2.87s |
| **Frontend Vitest Suite** | **PASS** | 38/38 tests passed across 8 test suites in 1.58s |
| **TypeScript Validation** | **PASS** | `pnpm typecheck` passed with 0 errors |
| **Desktop Production Build** | **PASS** | `tsc && vite build` built clean in 815ms |
| **Ruff Linter** | **PASS** | All checks passed clean |

---

### 9. Regression Status

- **Phase 0 (Steps 0.1 – 0.7):** **PASS**
- **Phase 1 / Step 1.1:** **PASS**
- **Phase 1 / Step 1.2:** **PASS**
- **Phase 1 / Step 1.3:** **PASS**

---

### 10. Remaining Issues

None.

---

### 11. Phase Status

**PHASE 1 / STEP 1.4 — PASS**
