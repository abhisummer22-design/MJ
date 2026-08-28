# MJ — Phase 1 / Step 1.2 Report
## NLP Input Understanding & Normalization

**Date:** 2026-08-28  
**Status:** PHASE 1 / STEP 1.2 — PASS  

---

### 1. Implementation Summary

In Phase 1 / Step 1.2, the first NLP understanding and normalization layer was created in `apps/mj-engine/mj/nlp/`. This establishes a provider-independent, deterministic pipeline that cleans raw input, preserves original text verbatim, detects language (English, Hindi, Hinglish, Mixed), and extracts initial utterance classification markers:

1. **Text Normalization (`mj/nlp/normalizer.py`):**
   - Implemented `TextNormalizer` using Unicode NFKC normalization.
   - Collapses excessive whitespace, tabs, and newlines into single spaces.
   - Normalizes repeated punctuation (`???` -> `?`, `!!!` -> `!`).
   - Validates against empty/null input without mutating semantic words.

2. **Language Detection (`mj/nlp/language.py`):**
   - Implemented `LanguageDetector` classifying text into `EN`, `HI`, `HINGLISH`, `MIXED`, or `UNKNOWN`.
   - Distinguishes pure Devanagari script (`HI`), Romanized Hindi vocabulary (`HINGLISH`), pure Latin English (`EN`), and mixed multi-script inputs (`MIXED`).

3. **Utterance Classification (`mj/nlp/classifier.py`):**
   - Implemented `UtteranceClassifier` extracting heuristic indicators for questions (`is_question`), imperative commands (`is_command`), and casual social interaction (`is_conversational`).
   - Assigns a primary `UtteranceCategory` (`QUESTION`, `COMMAND`, `CONVERSATIONAL`, `AMBIGUOUS`).

4. **Structured NLP Domain Contract (`mj/nlp/models.py`):**
   - `NormalizedInput` model encapsulates `raw_text`, `normalized_text`, `language`, `input_type`, `is_question`, `is_command`, `is_conversational`, `confidence`, and correlation metadata.

5. **Orchestration Service (`mj/nlp/service.py`):**
   - `NLPService` coordinates normalization, language detection, and classification in one cohesive local pipeline.
   - Integrated into `/chat` and `/ws` request pipelines to enrich stored message metadata while preserving the real-time streaming path.

---

### 2. NLP Architecture

```text
Raw User Input
      ↓
TextNormalizer (Unicode NFKC, Whitespace Collapse, Punctuation Cleanup)
      ↓
LanguageDetector (Devanagari vs Latin Script vs Hinglish Lexicon)
      ↓
UtteranceClassifier (Question vs Command vs Conversational Heuristics)
      ↓
NormalizedInput (DTO Contract for Context & Reasoning Layers)
```

---

### 3. Language Behavior

* **English (`EN`):**
  - `"Open Notepad"` -> `LanguageCode.EN`, `is_command=True`
  - `"What is Python?"` -> `LanguageCode.EN`, `is_question=True`
  - `"Hello MJ"` -> `LanguageCode.EN`, `is_conversational=True`
* **Hindi (`HI`):**
  - `"नोटपैड खोलो"` -> `LanguageCode.HI`, `is_command=True`
  - `"आज का मौसम क्या है?"` -> `LanguageCode.HI`, `is_question=True`
  - `"नमस्ते, तुम कैसे हो?"` -> `LanguageCode.HI`, `is_conversational=True`
* **Hinglish (`HINGLISH`):**
  - `"Notepad kholo"` -> `LanguageCode.HINGLISH`, `is_command=True`
  - `"Volume thoda kam kar do"` -> `LanguageCode.HINGLISH`, `is_command=True`
  - `"Aaj bahut thak gaya hoon"` -> `LanguageCode.HINGLISH`, `is_conversational=True`
* **Mixed (`MIXED` / `HINGLISH`):**
  - `"Please mera volume thoda kam kar do"` -> `is_command=True`

---

### 4. Classification Behavior

* **Question (`QUESTION`):** Triggered by `?`, interrogative starters (`what`, `why`, `how`, `is`, `can`), or Hindi question markers (`kya`, `kaise`, `kyun`, `क्या`, `कैसे`).
* **Command (`COMMAND`):** Triggered by imperative action verbs (`open`, `launch`, `close`, `set`) or Hindi command markers (`kholo`, `karo`, `chalao`, `kar do`, `खोलो`, `करो`).
* **Conversational (`CONVERSATIONAL`):** Triggered by social greetings and casual phrases (`hello`, `namaste`, `thanks`, `shukriya`, `thak gaya`).
* **Ambiguous (`AMBIGUOUS`):** Assigned when no distinct command or question markers dominate, avoiding forced false certainty.

---

### 5. Files Created

- `apps/mj-engine/mj/nlp/constants.py` — NLP enumerations and lexical dictionaries.
- `apps/mj-engine/mj/nlp/models.py` — `NormalizedInput` and classification models.
- `apps/mj-engine/mj/nlp/normalizer.py` — `TextNormalizer` implementation.
- `apps/mj-engine/mj/nlp/language.py` — `LanguageDetector` implementation.
- `apps/mj-engine/mj/nlp/classifier.py` — `UtteranceClassifier` implementation.
- `apps/mj-engine/mj/nlp/service.py` — `NLPService` pipeline orchestrator.
- `apps/mj-engine/mj/nlp/__init__.py` — Package exports.
- `apps/mj-engine/mj/tests/unit/test_nlp.py` — 12 unit tests for normalization, language detection, and classification.

---

### 6. Files Modified

- `apps/mj-engine/mj/api/routes/chat.py` — Passed user text through `NLPService.normalize()`.
- `apps/mj-engine/mj/api/routes/ws.py` — Normalized WebSocket user prompts.
- `apps/mj-engine/mj/main.py` — Added friendly root index endpoint (`GET /`).

---

### 7. Test Results

| Test Suite / Area | Status | Result Details |
| :--- | :--- | :--- |
| **NLP Unit Tests** | **PASS** | 12/12 tests in `test_nlp.py` |
| **Backend Pytest Suite** | **PASS** | 62/62 tests passed across all unit and integration test suites in 1.86s |
| **Frontend Vitest Suite** | **PASS** | 34/34 tests passed across 7 test suites in 1.34s |
| **TypeScript Validation** | **PASS** | `pnpm typecheck` passed with 0 errors |
| **Desktop Production Build** | **PASS** | `tsc && vite build` built clean in 656ms |
| **Ruff Linter** | **PASS** | All checks passed clean |
| **AI Integration & WebSocket** | **PASS** | Live streaming and /chat continue to operate seamlessly |

---

### 8. Regression Status

- **Phase 0 (Steps 0.1 – 0.7):** **PASS**
- **Phase 1 (Step 1.1):** **PASS**

---

### 9. Remaining Issues

None.

---

### 10. Phase Status

**PHASE 1 / STEP 1.2 — PASS**
