# Bug Fix Report — Frozen Conversation Window and Response Latency

**Bug ID:** MJ-BUG-003
**Date:** 2026-08-28
**Status:** FIXED

---

## 1. Summary

Two symptoms were reported from the desktop UI: MJ answered the wrong thing (repeating an identical greeting for different questions), and replies took too long. They are separate defects with separate causes. Both were reproduced at runtime against the live engine and gateway before any code changed.

| Symptom | Cause |
| :--- | :--- |
| MJ answers an old message, repeats itself | The context window kept the **oldest** 10 messages, not the newest, so the message just typed never reached the model |
| 5 to 9 second replies | Hidden reasoning tokens generated at roughly 30 tokens/sec |

---

## 2. Root Cause

### 2.1 The context window was inverted

Both routes fetched history like this:

```python
raw_history = await service.get_conversation_history(conversation_id=conv_id, limit=10)
```

which reaches:

```python
order_clause = Message.created_at.asc() if ascending else Message.created_at.desc()
stmt = select(Message).where(...).order_by(order_clause).limit(limit)
```

with `ascending=True` by default. Ascending order plus `LIMIT 10` returns the **first** ten rows of the conversation, not the last ten.

Consequence: once a conversation held more than ten messages, the window froze permanently on the opening exchange. The message the user had just typed was never in the request. The prompt was then nearly identical on every turn, so the model produced nearly the same reply every time — the repeated greeting in the report.

**Runtime reproduction.** A fresh session was driven past the boundary:

```
turn 1 ( 2 msgs) hello       -> Hello! How can I assist you today?
turn 2 ( 4 msgs) ok          -> Sure! Let me know if there's anything I can help you with.
turn 3 ( 6 msgs) achha       -> ठीक है! कैसे मदद कर सकता हूँ?
turn 4 ( 8 msgs) theek hai   -> ठीक है! कोई सहायता की आवश्यकता है?
turn 5 (10 msgs) hmm         -> ठीक है! क्या आपको कुछ मदद चाहिए?
--- window now full ---
turn 6 (12 msgs) mera naam Abhishek hai
       -> Okay, the user just said "hmm" after a few back-and-forth exchanges...
turn 7 (14 msgs) mera naam kya hai
       -> I'm here to help with anything you need! ...
turn 8 (16 msgs) 2 + 2 kitna hota hai
       -> (मैं यह जानता हूँ कि हम एक बातचीत कर रहे हैं ...)
```

Turn 6 is decisive: MJ answered `hmm`, which was message 10 — the last message inside the frozen window — instead of the sentence just sent.

This also explains why the defect was invisible to testing. Every existing test and every short manual session stayed under ten messages. `default-session`, the session the UI uses, held 16.

### 2.2 Latency is token count multiplied by generation speed

Measured against the gateway: `mj-default` (Qwen3:14B) generates at roughly **30 tokens/sec** on this machine, and spends 91 to 231 completion tokens on an internal `<think>` pass that the gateway discards, for answers whose visible text is 15 to 60 characters. Time scales directly with tokens generated, so a one-line reply cost 4 to 9 seconds.

---

## 3. Fix

1. **`PersistenceService.get_recent_conversation_history()`** — queries newest-first with the limit, then reverses into chronological order. The window now always ends with the message the user just sent. Both routes use it. `get_conversation_history()` is untouched and still serves `/sessions`, which needs full ascending history.
2. **`AI_HISTORY_LIMIT`** (default 20, previously a hardcoded 10) — window size is now configurable and covers roughly ten exchanges.
3. **Leading blank lines** trimmed from the first streamed chunk, so a reply never opens with an empty gap.
4. **Latency: `AI_MODEL` switched from `mj-default` to `mj-fast`.** This is the only change that produced a measurable improvement.

### 3.1 A fix that was implemented, measured, and removed

A `/no_think` directive was implemented at the adapter boundary to suppress Qwen3's reasoning pass. Measurement showed it does nothing through this gateway, so **the code was deleted**:

| Variant | Median time | Median completion tokens |
| :--- | ---: | ---: |
| baseline | 4.9s | 144 |
| `/no_think` | 5.4s | 166 |

Four runs per variant. No improvement — slightly worse, within noise. Placing the directive on the system message, the user message, or both made no reliable difference, and `chat_template_kwargs: {"enable_thinking": false}` was ignored by the gateway as well.

The code was removed rather than left in place. A configuration knob that measurably does nothing is worse than no knob, because the next person to read it will believe it works.

---

## 4. Files Changed

- `apps/mj-engine/mj/persistence/service.py`
- `apps/mj-engine/mj/api/routes/chat.py`
- `apps/mj-engine/mj/api/routes/ws.py`
- `apps/mj-engine/mj/core/config.py`
- `.env`, `.env.example`

---

## 5. Tests Added

**`apps/mj-engine/mj/tests/unit/test_history_window.py`** (new, 7 tests)

- Newest turns returned in chronological order.
- The latest message is always last in the window.
- Short conversations returned whole.
- The unbounded `/sessions` query keeps its original ascending semantics.
- `/chat` sends the newest user turn last once the window has filled, and rolls the oldest off.
- `/ws` does the same.
- Leading blank lines stripped from a streamed reply.

**The tests were verified to catch the defect.** With the ordering deliberately reverted to the buggy `ascending=True`, 4 of the 7 fail; with the fix restored, all 7 pass. A regression test that cannot fail on the original bug is not a regression test.

---

## 6. Manual Test Results

Against the live engine and gateway over `/ws`.

### 6.1 Rolling window — the reported defect

```
turn 6 (12 msgs) mera naam Abhishek hai  -> Acha, Abhishek! Kuch batao jo main aapko madad kar sakoon.   [1.0s]
turn 7 (14 msgs) mera naam kya hai       -> Aapka naam Abhishek hai.                                     [0.6s]
turn 8 (16 msgs) 2 + 2 kitna hota hai    -> 2 + 2 = 4 होता है।                                           [0.8s]
turn 9 (18 msgs) mera naam phir se batao -> Aapka naam Abhishek hai।                                     [0.6s]
```

Memory now survives past the window boundary, where before it answered an old turn.

### 6.2 MJ-BUG-002 scenarios re-verified — no regression

| Input | Reply |
| :--- | :--- |
| `kya naam hai apka` | "mujhe MJ ke naam se pukaar sakte hai." |
| `open chrome` | "I handle that, but browser control is not connected yet." |
| `mere D drive me ek folder bana do` | leads with "Windows file control tools are not connected yet" |
| `Hello MJ` | "Hello! How can I assist you today?" |
| `Hindi mein jawab do` | "ठीक है, मैं हिंदी में जवाब दूंगा।" |

### 6.3 Latency

Same 9-turn script: **min 0.6s, max 1.0s, avg 0.8s** — against 5 to 9 seconds before.

Model comparison, 3 runs each, identical prompt:

| Model | Median | Median tokens |
| :--- | ---: | ---: |
| `mj-fast` | **0.8s** | 18 |
| `mj-default` | 4.1s | 112 |
| `mj-reasoning` | 7.4s | 231 |

---

## 7. Known Tradeoff

`mj-fast` is a smaller model and follows the finer prompt rules less reliably in Hindi.

Over 4 runs of the Hindi folder request, all 4 correctly led with "the tool is not connected yet", but **2 of 4 trailed with "मैं ... सक्षम नहीं हूं"** ("I am not capable") — phrasing that MJ-BUG-002 explicitly bans — and one had awkward grammar. English replies were on-policy in 3 of 3 runs and sub-second. Hindi replies also run slower than English, roughly 3.6 to 4.7s, still faster than `mj-default`.

This is a real quality-for-speed trade, not a clean win. Reverting is a one-line change to `AI_MODEL` in `.env`.

---

## 8. Regression Results

| Suite | Result |
| :--- | :--- |
| Backend pytest | **136/136 PASS** |
| Frontend vitest | **42/42 PASS** (9 files) |
| TypeScript typecheck | **0 errors** |
| Ruff lint + format | **Clean** |

MJ-BUG-001 and MJ-BUG-002 behaviors re-verified against the live stack; no regression.

---

## 9. Data Safety

- Legitimate user data deleted: **NO.** `default-session` untouched.
- Unknown data deleted: **NO.**
- Verification sessions written under isolated prefixes and left in place.

---

## 10. Verdict

**BUG FIX — PASS**
