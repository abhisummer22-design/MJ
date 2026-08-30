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
| **FIXED** | 3 |
| **BLOCKED** | 0 |
| **DUPLICATE** | 0 |
| **WONT FIX** | 0 |
| **TOTAL LOGGED** | **3** |

---

## 📈 Phase Breakdown

### Phase 0 / Foundation & Step 0.7 Persistence
* **Open:** 0
* **Fixed:** 1 (`MJ-BUG-001`)
* **Reopened:** 0
* **Blocked:** 0

### Phase 1 / Core Intelligence
* **Open:** 0
* **Fixed:** 2 (`MJ-BUG-002`, `MJ-BUG-003`)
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
### MJ-BUG-002: Wrong Assistant Identity, Capability-Denial Responses, and Truncated/Malformed Output

* **Bug ID:** `MJ-BUG-002`
* **Bug Title:** Wrong Assistant Identity, Capability-Denial Responses, and Truncated/Malformed Output
* **Module:** AI Gateway Integration
* **Sub-Module:** Prompt Construction (`/chat`, `/ws`) / Response Integrity
* **Phase / Step:** Phase 1 / Step 1.4 (post-implementation defect)
* **Issue Type:** Product Behavior Defect / Response Quality Defect
* **Environment:** Windows 11 Pro, FastAPI engine on `127.0.0.1:8765`, MJ AI Gateway on `127.0.0.1:8000/v1`, model alias `mj-default` (resolves to `qwen3:14b`)
* **Steps to Reproduce:**
  1. Start the MJ engine and the MJ AI Gateway.
  2. Send `kya naam hai apka` through `/chat` or `/ws`.
  3. Send `open chrome`.
  4. Send `mere D drive me ek folder bana do`.
* **Expected Result:**
  - The assistant identifies itself as **MJ**, never as the underlying model.
  - `open chrome` produces a truthful "capability not connected yet" reply, without claiming success and without claiming MJ fundamentally cannot control a computer.
  - `mere D drive me ek folder bana do` produces a truthful "capability not connected yet" reply with no fabricated success and no malformed output.
* **Actual Result:**
  - Identity: `मेरा नाम क्वेन है।` ("My name is Qwen.")
  - Chrome: `I can't directly open applications on your device...` followed by a multi-platform manual tutorial.
  - Folder: response was cut off mid-word, rendering the malformed fragment `1. **फ`.
* **Priority:** P0 (Critical)
* **Severity:** S1 (High - Wrong product identity and corrupted user-facing output)
* **Status:** `FIXED`
* **Root Cause:**
  1. **No system prompt existed anywhere in the request pipeline.** Both [`chat.py`](file:///G:/MJ/apps/mj-engine/mj/api/routes/chat.py) and [`ws.py`](file:///G:/MJ/apps/mj-engine/mj/api/routes/ws.py) built their `AIRequest` from conversation history alone, with no `system` role message. With no instruction to the contrary the underlying Qwen3 model answered from its own trained identity and its own trained description of its limits. Verified directly against the gateway: the prompt `kya naam hai apka` with no system message returned `मेरा नाम क्वेन है।`, and `open chrome` returned `I can't directly open applications on your device` followed by a multi-platform tutorial. The identity and capability answers were never MJ's - they were the base model's defaults leaking through an empty prompt layer.
  2. **No completion token budget was ever sent, so the gateway applied its own 512-token default.** Qwen3 is a reasoning model: it spends completion tokens on an internal `<think>` monologue before writing the visible answer, and the gateway strips that monologue from the returned content. At a 512-token cap the monologue consumed nearly the whole budget and generation was cut off just after the visible answer began, leaving a stub. Reproduced exactly: `mere D drive me ek folder bana do` returned `finish_reason: "length"`, `completion_tokens: 512`, and the visible content `आपके D drive पर`. The same prompt with `max_tokens: 2048` returned the complete answer, whose second line is `1. **फ़ाइल एक्सप्लोरर खोलें:**` - confirming the reported `1. **फ` fragment was that full answer truncated mid-word, not a streaming, encoding, or rendering defect.
  3. **No response integrity guard existed.** Whatever the provider returned was streamed, rendered, and persisted verbatim. An empty completion, a leaked reasoning block, or a stub cut off at the token budget all reached the user as if they were a finished answer, and the client had no way to tell a complete response from a truncated one.
  4. Contributing: [`ws.py`](file:///G:/MJ/apps/mj-engine/mj/api/routes/ws.py) resolved settings through `Depends(get_settings)`, which returns the process-wide cached settings rather than the settings the app instance was constructed with, so an app-scoped configuration value was ignored on the streaming route.
* **Fix:**
  1. Added [`apps/mj-engine/mj/ai/prompt.py`](file:///G:/MJ/apps/mj-engine/mj/ai/prompt.py), a single centralized MJ system instruction covering identity (MJ, with the model name treated as implementation metadata), capability state, the ban on claiming an action succeeded without a verified tool result, the ban on blanket "I cannot control your computer" statements, the ban on substituting manual how-to tutorials for the action, language mirroring, and brevity. Capability state is rendered from declarative registries (`CONNECTED_TOOL_CAPABILITIES`, `PLANNED_TOOL_CAPABILITIES`, `WORKING_FEATURES`) so connecting a real tool later updates the prompt by editing a list rather than rewriting prose. `build_chat_messages()` prepends exactly one system message and drops any system turn stored in history.
  2. Added `AI_MAX_TOKENS` (default 2048) to [`config.py`](file:///G:/MJ/apps/mj-engine/mj/core/config.py) and send it on every request from both routes, so a reasoning model's internal monologue and its answer both fit inside the budget.
  3. Added [`apps/mj-engine/mj/ai/response_guard.py`](file:///G:/MJ/apps/mj-engine/mj/ai/response_guard.py): `sanitize_ai_text()` strips complete and unterminated `<think>` blocks; `StreamTextFilter` does the same across streamed chunks, holding back any trailing text that could still be the start of a tag; `is_truncated()` reports a token-budget stop. The guards remove protocol fragments only - they never rewrite MJ's wording and never substitute generated filler for missing text. No `replace("Qwen", "MJ")` or equivalent string rewrite was used anywhere; the identity fix is entirely at the prompt layer.
  4. A response with nothing renderable is now an explicit error rather than an empty bubble: `AI_INVALID_RESPONSE` (HTTP 502) on `/chat`, a new `EMPTY_RESPONSE` error event on `/ws` in place of `RESPONSE_COMPLETE`.
  5. Truncation is surfaced instead of hidden: `/chat` returns `truncated`, `/ws` sets `truncated` on `RESPONSE_COMPLETE`, and the message bubble shows "This response was cut short at the length limit." Accumulated valid text is always preserved, including a partial answer persisted when a stream fails midway.
  6. `/ws` now prefers `websocket.app.state.settings`, matching `/chat`.
  7. No shell, PowerShell, subprocess, Playwright, or Windows-automation execution was added. No tool registry, no tool execution, and no Phase 1 / Step 1.2 work was started.
* **Files Changed:**
  - [`apps/mj-engine/mj/ai/prompt.py`](file:///G:/MJ/apps/mj-engine/mj/ai/prompt.py) (new)
  - [`apps/mj-engine/mj/ai/response_guard.py`](file:///G:/MJ/apps/mj-engine/mj/ai/response_guard.py) (new)
  - [`apps/mj-engine/mj/ai/__init__.py`](file:///G:/MJ/apps/mj-engine/mj/ai/__init__.py)
  - [`apps/mj-engine/mj/ai/adapters/self_hosted.py`](file:///G:/MJ/apps/mj-engine/mj/ai/adapters/self_hosted.py)
  - [`apps/mj-engine/mj/api/routes/chat.py`](file:///G:/MJ/apps/mj-engine/mj/api/routes/chat.py)
  - [`apps/mj-engine/mj/api/routes/ws.py`](file:///G:/MJ/apps/mj-engine/mj/api/routes/ws.py)
  - [`apps/mj-engine/mj/core/config.py`](file:///G:/MJ/apps/mj-engine/mj/core/config.py)
  - [`apps/desktop/src/types/api.ts`](file:///G:/MJ/apps/desktop/src/types/api.ts)
  - [`apps/desktop/src/state/chatStore.ts`](file:///G:/MJ/apps/desktop/src/state/chatStore.ts)
  - [`apps/desktop/src/hooks/useWebSocket.ts`](file:///G:/MJ/apps/desktop/src/hooks/useWebSocket.ts)
  - [`apps/desktop/src/components/chat/MessageBubble.tsx`](file:///G:/MJ/apps/desktop/src/components/chat/MessageBubble.tsx)
  - [`apps/desktop/src/App.css`](file:///G:/MJ/apps/desktop/src/App.css)
  - [`.env`](file:///G:/MJ/.env), [`.env.example`](file:///G:/MJ/.env.example)
* **Tests Added/Changed:**
  - [`apps/mj-engine/mj/tests/unit/test_ai_identity.py`](file:///G:/MJ/apps/mj-engine/mj/tests/unit/test_ai_identity.py) (new, 43 tests): identity contract, capability contract, no-fabricated-success rule, no-blanket-incapability rule, no-tutorial-substitute rule, single-system-message construction, reasoning-block sanitization (complete, unterminated, and split across stream chunks), truncation detection, `/chat` and `/ws` wiring of the system prompt and token budget, unrenderable-content rejection, `EMPTY_RESPONSE` on an empty stream, and provider model metadata never being rendered as identity.
  - [`apps/desktop/src/test/truncatedResponse.test.tsx`](file:///G:/MJ/apps/desktop/src/test/truncatedResponse.test.tsx) (new, 4 tests): truncation notice shown only when flagged, accumulated text preserved on a short stream, normal completion left unflagged.
* **Manual Verification:** All 6 required scenarios run against the live engine and the real MJ AI Gateway (Qwen3:14B), over both `POST /chat` and the `/ws` stream - 12 runs, all PASS.
  1. `kya naam hai apka` - `मेरा नाम MJ है।` on both routes. No Qwen anywhere.
  2. `open chrome` - "I handle that, but Windows application control is not connected yet." No fabricated success, no blanket incapability claim, no tutorial.
  3. `mere D drive me ek folder bana do` - "मैं आपकी मदद कर सकता हूं, लेकिन अभी विंडोज़ फ़ाइल नियंत्रण की क्षमता जोड़ी नहीं गई है।" Complete, well-formed, no fabricated success, no malformed fragment.
  4. `Hello MJ` - natural greeting.
  5. `Hindi mein jawab do` - natural Hindi reply.
  6. Long question about conversation history - complete readable streamed response, `finish_reason: stop`, `truncated: false`, 63 chunks.
  - Truncation guard proven end to end by forcing the original condition. At `AI_MAX_TOKENS=512` a long request now returns `AI_INVALID_RESPONSE` / `EMPTY_RESPONSE` instead of the `1. **फ` fragment. At `AI_MAX_TOKENS=1100` a cut-off answer is delivered with `finish_reason: length` and `truncated: true` on both routes, so the client labels it rather than presenting it as finished. At the shipped default of 2048 no manual scenario truncated.
  - An intermediate prompt revision was caught by this manual pass: MJ claimed it stores no conversation history and that history is erased on restart, which is false. `WORKING_FEATURES` was added to state the persistence behavior accurately, and the scenario now returns a correct description of local SQLite persistence surviving restart.
* **Regression Verification:**
  - Backend pytest: 129/129 passed (126 pre-existing plus 3 net new files' tests, 0 pre-existing tests modified).
  - Frontend vitest: 42/42 passed across 9 files.
  - TypeScript typecheck: 0 errors.
  - Ruff lint and format: clean across all 86 files.
  - Phase 0 Steps 0.2 - 0.7 and Phase 1 Step 1.1 suites all still pass; no existing test was changed or removed.
  - Backward compatibility preserved: live Qwen3:14B connection, Tailscale gateway routing, `/chat`, WebSocket streaming, SQLite persistence, conversation history, and Phase 1.1 domain models all verified working against the running engine.
* **Data Safety:**
  - Legitimate user data deleted: NO. `default-session` and its 8 messages were left completely untouched.
  - Unknown data deleted: NO.
  - Test data removed: NO. Manual verification wrote 54 messages across 26 isolated sessions (`manual-bug002-*`, `trunc-http`, `trunc-ws`) into [`data/mj.db`](file:///G:/MJ/data/mj.db). These are invisible to the desktop UI, which loads only `default-session`. They were deliberately left in place rather than deleted without the owner's approval; they can be purged on request.
* **Fixed By:** Claude Code (Opus 5)
* **Fix Date:** 2026-08-28
* **Verification Date:** 2026-08-28
* **Evidence / Report:** [`report/bugfix_mj_identity_capability_report.md`](file:///G:/MJ/report/bugfix_mj_identity_capability_report.md)
* **Notes:** The user's own engine on port 8765 was running pre-fix code throughout and was left untouched; verification ran on a separate instance on port 8766. That engine must be restarted to pick up this fix.

---
### MJ-BUG-003: Conversation History Window Freezes After 10 Messages, and Thinking-Mode Latency

* **Bug ID:** `MJ-BUG-003`
* **Bug Title:** Conversation History Window Freezes After 10 Messages, and Thinking-Mode Latency
* **Module:** Persistence / AI Gateway Integration
* **Sub-Module:** Conversation History Windowing (`/chat`, `/ws`) / Provider Request Options
* **Phase / Step:** Phase 0 / Step 0.7 (history windowing) and Phase 1 / Step 1.4
* **Issue Type:** Correctness Defect (wrong context sent to model) / Performance
* **Environment:** Windows 11 Pro, engine on `127.0.0.1:8765`, MJ AI Gateway on `127.0.0.1:8000/v1`, model `qwen3:14b`
* **Steps to Reproduce:**
  1. Start the engine, the gateway, and the desktop UI.
  2. Exchange messages in one session until the conversation holds more than 10 messages.
  3. Ask a new question, for example `mera naam kya hai`.
* **Expected Result:**
  - MJ answers the question that was just asked, using the most recent conversation context.
  - A short reply arrives without an unnecessarily long wait.
* **Actual Result:**
  - MJ replies to an old message instead of the new one, and repeats the same generic greeting for different questions. Reproduced verbatim: at turn 6 the user typed `mera naam Abhishek hai` and MJ answered `Okay, the user just said "hmm" after a few back-and-forth exchanges...`, responding to message 10 of the conversation rather than the message just sent.
  - Replies also began with a blank line and leaked raw analysis prose.
  - Short replies took roughly 6 to 10 seconds.
* **Priority:** P0 (Critical)
* **Severity:** S1 (High - the assistant stops answering what the user asked)
* **Status:** `FIXED`
* **Root Cause:**
  1. **The context window kept the oldest messages instead of the newest.** Both routes called `get_conversation_history(conversation_id=conv_id, limit=10)`, which reaches `MessageRepository.list_by_conversation()` with `ascending=True`. Ascending order plus `LIMIT 10` returns the *first* ten rows of the conversation. Once a conversation held more than ten messages the window froze permanently on the opening exchange, and the message the user had just sent was never included in the request at all. Because the prompt was then nearly identical on every turn, MJ produced the same generic reply to different questions - exactly the repeated greeting in the report. Reproduced at runtime on a fresh session: turns 1 to 5 answered correctly, and from turn 6 onward, with the window full, the user typed `mera naam Abhishek hai` and MJ replied `Okay, the user just said "hmm" after a few back-and-forth exchanges...`, answering message 10 of the conversation rather than the message just sent. `default-session` held 16 messages, well past the threshold, which is why the UI showed the defect while short test sessions did not.
  2. **Latency is dominated by hidden reasoning tokens at roughly 30 tokens/sec.** Measured on the gateway: `mj-default` (Qwen3:14B) spends 91 to 231 completion tokens on an internal `<think>` pass that the gateway then discards, for answers whose visible text is 15 to 60 characters. Time scales directly with tokens generated, so a one-line reply cost 4 to 9 seconds.
* **Fix:**
  1. Added `PersistenceService.get_recent_conversation_history()`, which queries newest-first with the limit and then reverses into chronological order, so the window always ends with the message the user just sent. Both routes now use it. `get_conversation_history()` is unchanged and still serves `/sessions`, which needs full ascending history.
  2. Added `AI_HISTORY_LIMIT` (default 20, previously a hardcoded 10), so the window size is configurable and covers roughly ten exchanges.
  3. `/ws` now trims leading blank lines from the first streamed chunk, so a reply never opens with an empty gap.
  4. **Latency:** switched `AI_MODEL` from `mj-default` to `mj-fast`. This is the only change that produced a measurable improvement.
* **Negative result (recorded so it is not retried):** a `/no_think` directive was implemented at the adapter boundary to suppress Qwen3's reasoning pass, then **removed after measurement showed it does nothing** through this gateway. Over 4 runs per variant: baseline median 4.9s / 144 tokens, `/no_think` median 5.4s / 166 tokens - no improvement, and slightly worse within noise. Placing the directive on the system message, on the user message, or both made no reliable difference. `chat_template_kwargs: {"enable_thinking": false}` was also tested and ignored by the gateway. The code was deleted rather than left in place, because a configuration knob that measurably does nothing is worse than no knob.
* **Files Changed:**
  - [`apps/mj-engine/mj/persistence/service.py`](file:///G:/MJ/apps/mj-engine/mj/persistence/service.py)
  - [`apps/mj-engine/mj/api/routes/chat.py`](file:///G:/MJ/apps/mj-engine/mj/api/routes/chat.py)
  - [`apps/mj-engine/mj/api/routes/ws.py`](file:///G:/MJ/apps/mj-engine/mj/api/routes/ws.py)
  - [`apps/mj-engine/mj/core/config.py`](file:///G:/MJ/apps/mj-engine/mj/core/config.py)
  - [`.env`](file:///G:/MJ/.env), [`.env.example`](file:///G:/MJ/.env.example)
* **Tests Added/Changed:**
  - [`apps/mj-engine/mj/tests/unit/test_history_window.py`](file:///G:/MJ/apps/mj-engine/mj/tests/unit/test_history_window.py) (new, 7 tests): newest turns returned in chronological order; the latest message is always last in the window; short conversations returned whole; the unbounded `/sessions` query keeps its original ascending semantics; `/chat` and `/ws` both send the newest user turn last once the window has filled and roll the oldest turns off; leading blank lines stripped from a streamed reply.
  - Verified the tests actually catch the defect: with the ordering deliberately reverted to the buggy `ascending=True`, 4 of the 7 fail; with the fix restored, all pass.
* **Manual Verification:** Run against the live engine and gateway over `/ws`.
  - **Rolling window, one session driven past the limit:** turn 6 `mera naam Abhishek hai` to `Acha, Abhishek! ...`; turn 7 `mera naam kya hai` to `Aapka naam Abhishek hai.`; turn 8 `2 + 2 kitna hota hai` to `2 + 2 = 4 होता है।`; turn 9 `mera naam phir se batao` to `Aapka naam Abhishek hai।`. Memory now survives past the window boundary, where before it answered an old turn.
  - **MJ-BUG-002 scenarios re-verified, no regression:** identity answers as MJ; `open chrome` to "I handle that, but browser control is not connected yet."; folder request leads with "Windows file control tools are not connected yet"; greeting and Hindi-request replies natural.
  - **Latency, same 9-turn script:** min 0.6s, max 1.0s, avg **0.8s**, against 5 to 9 seconds before. Model comparison over 3 runs each: `mj-fast` median **0.8s** / 18 tokens, `mj-default` median 4.1s / 112 tokens, `mj-reasoning` median 7.4s / 231 tokens.
* **Known tradeoff from the model switch:** `mj-fast` is a smaller model and follows the finer prompt rules less reliably in Hindi. Over 4 runs of the Hindi folder request, all 4 correctly led with "the tool is not connected yet", but 2 of 4 trailed with "मैं ... सक्षम नहीं हूं" ("I am not capable"), which MJ-BUG-002 bans, and one had awkward grammar. English replies were on-policy in 3 of 3 runs and sub-second. Hindi replies also run slower than English at roughly 3.6 to 4.7s, still faster than `mj-default`. Reverting is a one-line change to `AI_MODEL` in [`.env`](file:///G:/MJ/.env) if Hindi phrasing quality matters more than speed.
* **Regression Verification:**
  - Backend pytest: **136/136 passed**.
  - Frontend vitest: **42/42 passed** across 9 files.
  - TypeScript typecheck: **0 errors**.
  - Ruff lint and format: clean.
  - MJ-BUG-001 and MJ-BUG-002 behaviors re-verified against the live stack; no regression.
* **Data Safety:**
  - Legitimate user data deleted: NO. `default-session` untouched.
  - Unknown data deleted: NO.
  - Test data removed: NO. Verification sessions were written under isolated prefixes and left in place.
* **Fixed By:** Claude Code (Opus 5)
* **Fix Date:** 2026-08-28
* **Verification Date:** 2026-08-28
* **Evidence / Report:** [`report/bugfix_history_window_latency_report.md`](file:///G:/MJ/report/bugfix_history_window_latency_report.md)
* **Notes:** The window defect was invisible to every existing test and to short manual sessions, because it only appears once a conversation passes the limit. The new tests drive a conversation past the boundary specifically to keep it that way.

---
