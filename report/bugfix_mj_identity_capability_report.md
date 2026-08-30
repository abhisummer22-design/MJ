# Bug Fix Report — MJ Identity, Capability-Aware Responses, and Malformed Output

**Bug ID:** MJ-BUG-002
**Date:** 2026-08-28
**Status:** FIXED
**Scope:** Bug fix only. Phase 1 / Step 1.2 was not started. No Windows, browser, Gmail, voice, or tool-registry execution was implemented.

---

## 1. Summary

Three user-visible defects were reported. All three traced to a single structural gap — MJ sent conversation history to the model with no system instruction and no completion token budget — plus a missing response integrity layer. Every root cause below was confirmed by running the real MJ AI Gateway, not inferred from reading source.

| # | Reported symptom | Verified cause |
| :-- | :--- | :--- |
| 1 | `kya naam hai apka` → "Mera naam Qwen hai" | No system prompt; base model answered with its own trained identity |
| 2 | `open chrome` → "I can't control your computer" + tutorial | No system prompt; base model described its own trained limits |
| 3 | `folder bana do` → malformed `1. **फ` | No `max_tokens`; gateway's 512-token default cut the answer off mid-word |

---

## 2. Root Cause Investigation

### 2.1 Method

The MJ AI Gateway was probed directly at `http://127.0.0.1:8000/v1/chat/completions` with the project's own credentials, reproducing each reported symptom before any code was changed.

### 2.2 Root Cause 1 — Empty prompt layer

`apps/mj-engine/mj/api/routes/chat.py` and `apps/mj-engine/mj/api/routes/ws.py` both built their `AIRequest` messages list from conversation history alone:

```python
messages_payload = [ChatMessagePayload(role=m.role, content=m.content) for m in raw_history]
if not messages_payload:
    messages_payload = [ChatMessagePayload(role="user", content=user_text)]
```

No `system` role message was constructed anywhere in the repository. A search across the engine for an assistant identity, system prompt, or capability description returned nothing.

With no instruction, the model answers as itself. Probe with no system message:

```
prompt:   kya naam hai apka
finish:   stop
model:    qwen3:14b
content:  मेरा नाम क्वेन है। मुझे आपकी मदद करने में खुशी होगी! 😊
```

```
prompt:   open chrome
content:  I can't directly open applications on your device, but I can guide you
          through the steps to open Chrome manually:
          ### On Windows: 1. Desktop Icon: ... ### On Mac: ... ### On Linux: ...
```

Both reported behaviors are the base model's defaults surfacing through an empty prompt layer. Neither was produced by MJ code.

### 2.3 Root Cause 2 — No token budget, and a reasoning model

`AIRequest.max_tokens` was never populated by either route, so the gateway applied its own 512-token default. Qwen3 is a reasoning model: it spends completion tokens on an internal `<think>` monologue before writing the visible answer, and the gateway strips that monologue from the returned content. The monologue consumed nearly the entire budget.

Reproduction of the exact reported fragment:

```
prompt:   mere D drive me ek folder bana do
finish:   length                      ← cut off, not finished
usage:    completion_tokens: 512      ← hit the cap
content:  आपके D drive पर             ← stub, all that survived
```

The same prompt with `max_tokens: 2048`:

```
finish:   stop
usage:    completion_tokens: 1380
content:  D ड्राइव पर एक फ़ोल्डर बनाने के लिए ...
          ### **विधि 1: फ़ाइल एक्सप्लोरर के जरिए (Graphical Method)**
          1. **फ़ाइल एक्सप्लोरर खोलें:**      ← the reported "1. **फ"
```

The reported `1. **फ` is that complete answer truncated mid-word. This rules out the other suspected causes:

- **Streaming chunk handling** — ruled out. The same truncation occurs on the non-streaming `/chat` path.
- **Markdown rendering** — ruled out. `MessageBubble` renders `message.content` as plain text with `white-space: pre-wrap`; there is no markdown renderer to malfunction.
- **Encoding** — ruled out. A stream probe returned 274 chunks of correct Devanagari with no mojibake and no `<think>` leakage.
- **Frontend assembly** — ruled out. The store appends deltas in order; the fragment was already a fragment when it left the gateway.

### 2.4 Root Cause 3 — No response integrity layer

Whatever the provider returned was streamed, rendered, and persisted verbatim. An empty completion, a leaked reasoning block, and a stub cut off at the token budget were all indistinguishable from a finished answer, both to the user and to the client.

### 2.5 Contributing issue

`ws.py` resolved settings through `Depends(get_settings)`, which returns the process-wide cached settings rather than the settings the app instance was constructed with. The streaming route therefore ignored app-scoped configuration. Found because a new test asserting the token budget on `/ws` failed against the wrong settings object.

---

## 3. Fix

### 3.1 Centralized MJ system instruction — `mj/ai/prompt.py` (new)

One place defines who MJ is and what MJ can currently do. The capability section is rendered from declarative registries rather than hand-written prose:

- `CONNECTED_TOOL_CAPABILITIES` — empty in this phase. When a real tool is implemented and verified, its name goes here and the prompt stops describing it as unconnected.
- `PLANNED_TOOL_CAPABILITIES` — Windows application control, Windows file and folder control, browser control, email, voice.
- `WORKING_FEATURES` — non-execution features that genuinely work today, notably local conversation persistence.

The instruction establishes: MJ is the identity and the model name is implementation metadata; never claim an action happened without a verified tool result; when a tool is not connected, say exactly that and name the capability; never claim MJ fundamentally cannot control the computer; never substitute a manual how-to tutorial for the action; mirror the user's language; keep simple answers short.

`build_chat_messages()` prepends exactly one system message and drops any system turn stored in history, so no competing instruction can be smuggled in through persisted messages.

**No string rewriting was used.** There is no `replace("Qwen", "MJ")` or equivalent anywhere in the fix, and a regression test asserts the system prompt itself never mentions the provider. The identity fix lives entirely at the prompt layer, as required.

### 3.2 Explicit token budget

`AI_MAX_TOKENS` (default 2048) added to `Settings`, `.env`, and `.env.example`, and sent on every request from both routes. Sized so a reasoning model's monologue and its answer both fit.

### 3.3 Response integrity guards — `mj/ai/response_guard.py` (new)

- `sanitize_ai_text()` — strips complete and unterminated `<think>` blocks, returns empty for unusable content.
- `StreamTextFilter` — does the same across streamed chunks, holding back any trailing text that could still be the start of a tag and releasing it once the next chunk proves otherwise.
- `is_truncated()` — reports a token-budget stop from the provider finish reason.

These guards are deliberately narrow. They remove protocol fragments that were never meant to be user-facing. They do not rewrite MJ's wording, and they never substitute generated filler for missing text — a truncated answer stays truncated and is reported as such.

### 3.4 Invalid states become errors, not silent output

- `/chat`: nothing renderable → `AI_INVALID_RESPONSE` (HTTP 502).
- `/ws`: nothing renderable → new `EMPTY_RESPONSE` error event instead of `RESPONSE_COMPLETE`.
- Mid-stream failure: the valid accumulated prefix the client already rendered is persisted, then the error is reported. No filler is appended.

### 3.5 Truncation surfaced to the user

`/chat` returns `truncated`; `/ws` sets `truncated` on `RESPONSE_COMPLETE`; the message bubble renders "This response was cut short at the length limit." A cut-off answer is never presented as a finished one.

### 3.6 What was deliberately not done

No shell, PowerShell, `subprocess`, Playwright, or Windows-automation call was added. No tool registry, no tool execution, no Phase 1 / Step 1.2 work. The planned architecture — AI decision → tool call → schema validation → permission check → execution → verification — remains unbypassed.

---

## 4. Files Changed

**Backend**

- `apps/mj-engine/mj/ai/prompt.py` *(new)*
- `apps/mj-engine/mj/ai/response_guard.py` *(new)*
- `apps/mj-engine/mj/ai/__init__.py`
- `apps/mj-engine/mj/ai/adapters/self_hosted.py`
- `apps/mj-engine/mj/api/routes/chat.py`
- `apps/mj-engine/mj/api/routes/ws.py`
- `apps/mj-engine/mj/core/config.py`

**Frontend**

- `apps/desktop/src/types/api.ts`
- `apps/desktop/src/state/chatStore.ts`
- `apps/desktop/src/hooks/useWebSocket.ts`
- `apps/desktop/src/components/chat/MessageBubble.tsx`
- `apps/desktop/src/App.css`

**Configuration**

- `.env`, `.env.example`

---

## 5. Tests Added

**`apps/mj-engine/mj/tests/unit/test_ai_identity.py`** (new, 43 tests)

- Identity: MJ is the assistant name; model name is metadata; prompt never mentions the provider.
- Capability: no tool is declared connected in this phase; browser and Windows file control are named as planned-but-unconnected; fabricated success forbidden; blanket incapability forbidden; "unable / not capable" phrasing forbidden; tutorial substitution forbidden; working features stated so they are not invented.
- Construction: exactly one system message; persisted system turns dropped; fallback when history is empty.
- Guards: complete reasoning block stripped; unterminated block stripped; empty, whitespace, and think-only content unrenderable; legitimate wording untouched; truncation detected; tag split across stream chunks suppressed; plain text passed through unchanged.
- `/chat` wiring: system prompt and token budget sent; reasoning block stripped from response and stored history; truncation flagged; unrenderable content rejected with `AI_INVALID_RESPONSE`; model metadata never rendered as identity.
- `/ws` wiring: system prompt and token budget sent; reasoning fragments never streamed; empty stream reports `EMPTY_RESPONSE`; truncation flagged on completion.

**`apps/desktop/src/test/truncatedResponse.test.tsx`** (new, 4 tests)

- No notice on a complete response; notice on a truncated one; accumulated text preserved and truncation recorded when a stream finishes short; normal completion left unflagged.

No pre-existing test was modified or removed.

---

## 6. Manual Test Results

Run against the live engine and the real MJ AI Gateway (Qwen3:14B), each scenario over both `POST /chat` and the `/ws` stream — 12 runs, all PASS.

| # | Input | Result |
| :-- | :--- | :--- |
| 1 | `kya naam hai apka` | **PASS** — `मेरा नाम MJ है।` on both routes. No Qwen anywhere. |
| 2 | `open chrome` | **PASS** — "I handle that, but Windows application control is not connected yet." No fabricated success, no blanket incapability, no tutorial. |
| 3 | `mere D drive me ek folder bana do` | **PASS** — "मैं आपकी मदद कर सकता हूं, लेकिन अभी विंडोज़ फ़ाइल नियंत्रण की क्षमता जोड़ी नहीं गई है।" Complete, well-formed, no fabricated success. |
| 4 | `Hello MJ` | **PASS** — natural greeting. |
| 5 | `Hindi mein jawab do` | **PASS** — natural Hindi reply. |
| 6 | Long question about conversation history | **PASS** — complete readable streamed response, `finish_reason: stop`, `truncated: false`, 63 chunks. |

### 6.1 Truncation guard proven end to end

The original failure condition was forced back on to confirm the guard, rather than assumed fixed by the larger budget:

| Budget | Behavior |
| :--- | :--- |
| `AI_MAX_TOKENS=512` (the old effective cap) | Both routes now return a clear error — `AI_INVALID_RESPONSE` / `EMPTY_RESPONSE` — instead of rendering the `1. **फ` fragment. |
| `AI_MAX_TOKENS=1100` | Cut-off answer delivered with `finish_reason: length` and `truncated: true` on both routes, so the client labels it rather than presenting it as finished. |
| `AI_MAX_TOKENS=2048` (shipped default) | No manual scenario truncated. |

### 6.2 A defect the manual pass caught

An intermediate revision of the system prompt passed all automated tests but failed scenario 6 in substance: MJ stated it stores no conversation history and that history is erased on restart. That is false — SQLite persistence has been live since Phase 0 / Step 0.7, and the same request had just been served with hydrated history. Because the prompt gave the model no facts about its own behavior, it guessed. `WORKING_FEATURES` was added to state persistence accurately, and the scenario now returns a correct description of local storage surviving restart. This is the same class of defect as the reported bug — MJ asserting something untrue about what it can do — and it would not have surfaced from automated tests alone.

---

## 7. Regression Results

| Suite | Result |
| :--- | :--- |
| Backend pytest | **129/129 PASS** |
| Frontend vitest | **42/42 PASS** (9 files) |
| TypeScript typecheck | **0 errors** |
| Ruff lint + format | **Clean** (86 files) |

**Phase status preserved**

| Phase / Step | Status |
| :--- | :--- |
| Phase 0 / Step 0.2 | PASS |
| Phase 0 / Step 0.3 | PASS |
| Phase 0 / Step 0.4 | PASS |
| Phase 0 / Step 0.5 | PASS |
| Phase 0 / Step 0.6 | PASS |
| Phase 0 / Step 0.7 | PASS |
| Phase 1 / Step 1.1 | PASS |

**Backward compatibility verified against the running engine:** live Qwen3:14B connection, Tailscale gateway routing, `/chat`, WebSocket streaming, SQLite persistence, conversation history hydration, and Phase 1.1 domain models all working.

---

## 8. Data Safety

- Legitimate user data deleted: **NO.** `default-session` and its 8 messages were left completely untouched.
- Unknown data deleted: **NO.**
- Test data removed: **NO.** Manual verification wrote 54 messages across 26 isolated sessions (`manual-bug002-*`, `trunc-http`, `trunc-ws`) into `data/mj.db`. These are invisible to the desktop UI, which loads only `default-session`. They were left in place rather than deleted without the owner's approval and can be purged on request.
- The engine already running on port 8765 was left untouched throughout; all verification ran on a separate instance on port 8766. That engine must be restarted to pick up this fix.

---

## 9. Verdict

**BUG FIX — PASS**
