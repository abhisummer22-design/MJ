# MJ — Handover

**As of:** the commit this file ships in, on `main` and `demo` (kept identical).

This is the state-of-the-project document. It is written for whoever picks MJ up next —
including a future session with no memory of this one — and it is deliberately blunt about
what is unfinished and what is only *probably* working.

---

## 1. What MJ is

A voice-first personal assistant for Windows 10/11. Monorepo:

| Path | What it is | Stack |
| --- | --- | --- |
| `apps/mj-engine` | The engine: reasoning, tools, memory, voice | Python 3.12, FastAPI, `uv` |
| `apps/desktop` | The desktop app | Tauri 2 (Rust) + React 19 + Vite, `pnpm` |
| `docs/` | Roadmap, specs, setup guides | — |

The Rust side (`apps/desktop/src-tauri`) also owns the engine's lifecycle: it spawns the
Python process, hands it a session token, and probes it for readiness.

---

## 2. Roadmap status

Per `docs/MJ_Development_Roadmap_v2.md`, Phase 0 through Phase 6 was the whole plan.

| Phase | Scope | State |
| --- | --- | --- |
| 0 | Foundation | Done |
| 1 | Reasoning, memory, task engine | Done |
| 2 | Windows system control | Done |
| 3 | Web search + browser | Done |
| 4 | Gmail | **Not implemented.** Built once, then removed at the user's request. |
| 5 | Voice | Done |
| 6 | Advanced personal AI (6.1–6.10) | Done |

Work done past the roadmap: a custom `hey_mj` wake word (trained locally), and an activity
dashboard built on a particle sphere - now the app's one screen, with chat merged into it
(see §4.3).

The routing layer still carries `RouteType.GMAIL_ACTION` / `DecisionType.GMAIL_TOOL` and a
`gmail.send` risk policy entry. Those predate any Gmail implementation - they were laid
down with the original agentic architecture (`aa45e64`), before this project's session
history even starts - and are harmless scaffolding with no tool behind them: a message that
routes there today falls through the same way any other unconnected capability does. Leave
them alone unless Gmail is being built again; ripping them out is a different, larger, and
currently unmotivated change.

**There is no "next phase" defined.** Anything further is new scope.

---

## 3. Verification baseline

Run all three before believing anything works:

```bash
cd apps/mj-engine && uv run pytest -q
```
→ 1574 passed without `mj/tests/manual` (unit 1482, integration + e2e 92; about 100 seconds). With
`mj/tests/manual`: 76 more passed and 8 skipped (live internet and a physical display's brightness).

```bash
pnpm test:desktop && pnpm typecheck && pnpm build:desktop
```
→ 280 passed, typecheck clean, build clean

```bash
cd apps/desktop/src-tauri && cargo test
```
→ 7 passed

### The pytest trap that CI catches and local runs do not

`asyncio_mode = "auto"` lives in `apps/mj-engine/pyproject.toml`. pytest picks its rootdir
from its *arguments*, so:

- Running from `apps/mj-engine` finds that config → bare `async def` tests are collected.
- CI runs `uv run --package mj-engine pytest --ignore=apps/mj-engine/mj/tests/manual` from
  the **repo root** → that config is never read → strict mode → every unmarked coroutine
  test errors out.

**Write async tests with an explicit `@pytest.mark.asyncio`.** The suite does this over 500
times; a batch of tests missed it once and broke CI while passing locally. To check before
pushing, run exactly what CI runs, from the repo root.

`mj/tests/manual/` drives real hardware (display brightness). Those tests are flaky inside
a full local run and pass in isolation; CI skips them (Windows-only guards on Linux).

---

## 4. Known open issues

### 4.1 The dashboard button looked broken - root cause found, worth remembering

A report came in that the header's dashboard button did nothing in the user's Tauri
window, with no console error, while the same page worked from every angle it could be
tested from outside that window (a browser against their own dev server, a production
build, direct inspection of the served bundle). Rather than keep guessing, a second,
independent trigger (Ctrl+Shift+D) was added specifically to localize the fault.

The shortcut worked immediately. That meant the panel, the lazy-loaded `three` chunk, and
WebGL were all fine - the header button was the only thing not working for that user. The
button was correctly wired and hit-testable at their exact window size, but it sat directly
beside the refresh button as a nearly identical small circular glyph (`◎` next to `↻`).
Clicking the wrong one produces exactly this symptom: no visible effect, no error.

First fixed by making the dashboard the default view (MJ opened on it; closing it revealed
the chat) and changing its glyph to `▦`, clearly distinct from `↻`. Ctrl+Shift+D worked as a
second path in.

That open/close design is gone now (see §4.3) - there is no button and no glyph left to
confuse with anything.

The lesson, not just the fix: when two controls are adjacent, similarly shaped, and one is
reported as "doing nothing," suspect the wrong one is being pressed before suspecting the
code. A second, independent way to trigger the same action is often the fastest way to find
out which half of that is true.

A second, costlier mixup followed the same session: a user report of "this dashboard keeps
coming back, remove it" was taken at face value and the entire feature was deleted (then
restored once the actual complaint turned out to be the *proactive-suggestions* banner -
"N action(s) waiting for your approval" - which the user had been calling "dashboard," not
the particle sphere. The sphere had barely been seen at all, because a stale Tauri window
(see §5.1's pattern) kept showing the plain chat underneath it instead. When "remove this"
arrives without a screenshot naming the exact element, get one before deleting a feature -
two visually distinct things sharing one colloquial name is an easy trap.

### 4.3 The dashboard and the chat are now one screen, not two

The open/close design described in §4.1 is gone. A user reported that its close (`×`)
button routinely dropped them back into a bare chat screen they did not want to see, and
asked for the two to be merged into a single screen with nothing left to cancel out of.

`DashboardPanel` no longer takes `open`/`onClose` props - it always renders, has no close
button, and takes the chat as `children` instead of the chat living behind it: `App.tsx`
passes `<SuggestionsStrip />`, `<TaskProgress />` and `<ChatArea />` into it, and they render
inside `.dashboard-chat`, below the sphere/readouts HUD (`.dashboard-hud`), in the same
scroll region. The header's `▦` button, the `Ctrl+Shift+D` shortcut, and the `dashboardOpen`
state in `App.tsx` are all gone with it - there is nothing left to toggle.

One consequence worth knowing: the sphere (`ParticleSphere`, still lazy-loaded) is now
always `active`, since there is no closed state that would otherwise stop its render loop.
§5.3's "expensive-when-open, free-when-closed" framing no longer applies - it is simply
always on for the life of the session.

### 4.5 Text chat: the AI model chooses the tool (and what that took to get right)

Before, text chat routed commands with a keyword cascade (`AgentController._resolve_tool_and_args`). On 41
everyday commands it got 17 right, ran the wrong tool or arguments for 7 (`close notepad` *opened* it) and
answered 17 with a chat reply, and even a correct route ended in "All 1 task step(s) completed", never showing
the answer to "cpu kitna use ho raha hai". Voice already let Gemini pick tools, so text chat now does the same.

- **Where:** `mj/agent/llm_turn.py` (the turn), `mj/agent/llm_tools.py` (what the model may call), opened
  from `api/routes/ws.py` before the keyword router. One streaming request carries a 19-tool catalogue: if the
  model just answers, that is the reply; if it asks for tools they run through the same `AgentLoop`
  (permission, confirmation, verification, recovery), then the model words the real outcome. The keyword
  router is still the fallback when the model is off, unreachable, cannot call functions, or is slower than
  `AGENT_LLM_ROUTER_TIMEOUT`. Switch: `AGENT_LLM_ROUTING` (`auto`/`on`/`off`; off under `APP_ENV=test`).
- **The catalogue is deliberately small.** The registry has 51 tools, mostly aliases (~15k tokens; a local
  model has 4k of context). The model gets one tool per capability, schemas flattened for Gemini's strictness,
  and never gets to set backend-only arguments (`overwrite_authorized`, `force`, `dry_run`...): `prepare_llm_call`
  strips them and sends any delete to `system.delete_file`, which asks first.
- **Do not "simplify" how history reaches the model.** Measured on local Qwen3 with simulated tools: 41/43
  commands right one at a time, but only **8/28 in a conversation**. After two text-only action replies in the
  history ("Calculator khul gaya") it stopped calling tools and answered "band kar diya" in words for the
  rest. Marking such replies with a `[MJ used tool]` note made it worse (it wrote the note itself). What works
  (28/28, then 56/56 on two more runs): action replies are saved with `actions` metadata,
  `history_for_model` takes them and their commands out of what the model reads and adds a short note of what
  was done, and each request ends with a reminder to call the function. Any change here needs the multi-turn
  check, not a single command: `uv run python scripts/check_tool_calling.py convo --rounds 3`, and `slip` for
  the model asking instead of calling (see "Model check" below). It plays commands through the real model turn
  with every tool simulated, so nothing on the PC is touched; `tests/unit/test_check_tool_calling_script.py`
  proves that no call it makes can reach a real tool.
- **Latency:** the follow-up request repeats the tool request's prompt with `tool_choice="none"`, so Ollama
  keeps its KV cache: the decision went from 3.2 s to 1.2 s. A request that starts differently pays ~2 s.
- **Not verified live: Gemini.** There is no key on the development laptop. Docs say Gemini 3 refuses
  `reasoning_effort="none"`, hence the `low` default for Gemini and Groq, and advise against a temperature
  below 1.0 on Gemini 3, so the adapter does not send one there. Run
  `uv run python scripts/check_ai.py gemini` on the PC after adding the key; it tests chat, function calling
  and streamed function calling, and never prints the key. Then `uv run python scripts/check_tool_calling.py
  single --provider gemini` (and `convo`, `slip`) to see whether it chooses MJ's tools as well as the local
  model does. Settings now has "Which AI answers first" (the default order asks the local model first, so a
  Gemini key alone is only a backup).
- **Approving a confirmation now runs the task** (`mj/agent/confirmation_flow.py`). It used to only mark the
  row APPROVED, so a delete could be asked for, approved and never happen. Now the waiting task is saved as
  `AWAITING_CONFIRMATION`; the approve/reject routes record the answer, hand it to
  `AgentController.schedule_confirmation_outcome` and return at once; and in the background an approval
  continues the stored task from the step that was waiting (earlier steps are not repeated; the permission
  engine still checks the approval is for exactly that tool, target and arguments and has not expired, and
  recovery retries honour it too), while a decline cancels the task. Either way the outcome reaches the chat
  as an ordinary reply (a `resume-...` request id over the RESPONSE_* events, so the UI needed no change) and
  is saved with `actions` metadata like any action reply. A second answer is refused (400) and never runs the
  action twice. Note the keyword router refuses "delete <path>" outright, so this path is reached through the
  AI model's `system__delete_file` call.
- **An unanswered confirmation now expires for real, and the screen hears how every one ended** (2026-09-20).
  Four faults hid each other. (1) Expiry was only checked when someone tried to approve, and the EXPIRED mark was
  rolled back by the very 400 that refused the approval, so an unanswered row stayed PENDING for ever. (2) The
  task behind it stayed `AWAITING_CONFIRMATION` for ever. (3) A decline (or an expiry) ends the task outside the
  agent loop, so the loop's closing event never came and the UI kept its "Running · step 1 of 1" card and busy
  orb. (4) `GET /confirmations/pending` returns a bare list but the app read `{confirmations: [...]}`, so nothing
  that was waiting was ever restored after a relaunch. Fixing (4) alone would have put every stale row over the
  app as a blocking window at each launch, which is why they were fixed together.
  - *Engine:* `ConfirmationService.expire_overdue_confirmations` marks overdue PENDING rows EXPIRED with a
    conditional UPDATE (an answer that landed a moment ago is never overwritten) and emits CONFIRMATION_RESOLVED.
    `mj/confirmation/sweeper.py` runs it every `CONFIRMATION_SWEEP_SECONDS` (default 30, 0 turns it off, tests get
    0 unless they ask), the first pass straight away at engine start, and lets go of each waiting task through
    `ConfirmationFlow`, which cancels it and sends `AGENT_CANCELLED` (a decline sends it too). The pending list
    expires overdue rows first and never offers one; the approve route commits the EXPIRED mark before it answers
    400. An expiry is announced in the chat only if it is under 15 minutes old (`RECENT_EXPIRY`) or the user just
    tried to approve; one found at start-up is only tidied up. Found on the way and closed: a second click on an
    already approved row, after its window, would have rewritten it to EXPIRED (the rollback had been hiding
    that); a decline for a task that had already finished would have marked it CANCELLED (`cancel_task`
    overwrites any status); and every step that asks raises a new confirmation, so an old one lapsing must not
    cancel a task that is waiting on a newer open one.
  - *App:* `getPendingConfirmations` reads the list. `App` asks again every time the engine (re)appears and
    applies the answer even when it is empty (`chatStore.reconcilePendingConfirmations`: the engine's list wins,
    a question that arrived over the socket during the request is kept, oldest first). `ConfirmationModal` lets
    go of a question the engine refuses with 400/404 (`isNoLongerWaiting`, from the new `ApiError.status`) rather
    than leave a window over the app that no button can close.
  - *Tests:* `mj/tests/unit/test_confirmation_lifecycle.py`; in the desktop tests `pendingConfirmations.test.tsx`
    and additions to `api`, `chatStore` and `confirmation`. Each safeguard was broken on purpose (30 in the engine,
    15 in the app) and a test failed every time. The same flow was also run on the real engine in-process (temp
    database, websocket, scripted model): expiry by the sweep alone, on listing and on a late approve, a
    decline, a relaunch with one old and one live question, approving the restored one: 40 checks, all passing.
  - *Not seen live:* a real relaunch of the desktop app with a question waiting (manual checklist section 14).
- **PC power, Wi-Fi/Bluetooth and screenshots** are tools now (`system.power_control`, `system.radio_control`,
  `system.screenshot`, each with its own package under `mj/tools/system/`).
  - *Power:* lock and cancel run at once; sleep and hibernate are MEDIUM risk with no prompt (sleep starts 5 s
    later so the reply can be delivered, and `cancel` stops it); sign out, restart and shutdown always ask
    first, and shutdown/restart count down 15 s so "cancel" (`shutdown /a`) works. Applications are never
    forced closed (`/f`).
  - *Radios:* the WinRT `Windows.Devices.Radios` API through one PowerShell script, no administrator rights.
    Status and turning on need no prompt; turning off asks first (it can cut the connection MJ is used over).
  - *Screenshots:* GDI capture of the whole virtual desktop with a small PNG encoder of our own (Pillow is only
    a transitive dependency), saved in `Pictures\Screenshots` or `SCREENSHOT_DIR`. Only the path and size are
    returned; the image never goes to the model. A one-colour picture is flagged `blank`: on a locked or
    switched-off screen Windows hands back black (seen on the dev laptop), and the tool says so.
  - *Safety design, do not weaken it:* (1) the security check fails towards asking. `assess_tool_risk` treats
    any action it does not recognise as the most serious one (`power_confirmation_tier`,
    `radio_needs_confirmation`), because the tool accepts spellings ("reboot", "log off") that a check of the
    raw text would miss. (2) An approval is bound to the exact action (`security/confirmation.py`, step 7), so
    "restart" cannot be replayed as "shutdown". (3) The real power and radio backends refuse to act under
    `APP_ENV=test`, so no test or end-to-end run can shut down, lock, sleep or cut the Wi-Fi of the machine it
    runs on; tests use fake backends and command runners.
  - *Not done / not seen:* the keyword router does not know these tools (they work when the AI model picks
    them). Turning Wi-Fi or Bluetooth off, sleeping and locking were exercised only against fakes and the
    confirmation gate, never on real hardware; only the read-only radio status and a screenshot ran for real.
    A screenshot of an unlocked screen has not been looked at yet: say "screenshot lo" once on the PC and open
    the file.
  - *Model check, 2026-09-20 (real qwen3:14b on the PC, tools simulated; run it again with
    `scripts/check_tool_calling.py`, about 15 minutes for all four checks):* single commands: 38/38 of the
    everyday ones still right, 28/28 of the new ones, 5/5 questions that must not trigger a tool. A 35-turn
    conversation, three rounds: 105/105. The first conversation run was 67/70 and taught two things.
    (1) The model sometimes answered a risky command with "kya aap waaqai band karna chahte hain?" instead of
    calling the tool, and that text-only reply in the history made the next risky commands do the same: 30 of
    36 after one such reply, and 2-6 of 36 even before any. `TURN_REMINDER` now names "are you sure?" and calls
    an earlier question a mistake: 0 of 108 after. A plain "never ask" left 18 of 36 after a slip and
    temperature 0 changed nothing, so do not shorten the reminder without re-running the multi-turn check.
    (2) "shutdown roko" was read as "shutdown"; the hint "(cancel karo, roko, mat karo)" in the power tool's
    description makes "cancel" right 30 of 30 (the same hint in the system prompt only reached 18 of 30).
  - *Token cost, measured on the PC's Ollama (context 4096):* the 19-tool catalogue is 9.6k characters (8.3k
    before). A fresh request is 3,618 tokens (3,693 for the follow-up) and about 4.0k after ten verbose chat
    messages. Past the context, Ollama drops the oldest messages by itself: 30 of 30 tool choices were still
    right with a history that did not fit, so the cost is forgotten history, not broken tools. Set
    `OLLAMA_CONTEXT_LENGTH=8192` on the PC to give it room.
- **Known gap:** the keyword router still has its own wrong routes; a message is only sent there when the
  model cannot be used.
- **Security fix that came with it:** `system.file_operations` with `operation: delete` was ALLOWed without
  confirmation (only the words of the target were checked). `assess_tool_risk` now reads `operation`.

### 4.4 `docs/SESSION_SHEET.md` is stale

It claims 501 backend / 47 frontend tests and was last touched 2026-08-29. The real numbers
are in §3. Either update it or delete it; leaving it is actively misleading.

### 4.6 Long-term memory: what counts as "remember this"

Every chat message and every finished voice turn goes through `MemoryExtractor` (`mj/memory/extractor.py`). It is
rule-based on purpose (no model call, so it cannot invent a memory) and keeps only two kinds of thing:

- **A request to remember**, and then only what the user wanted kept, not the request itself. First: "remember that X",
  "remember this: X", "yaad rakho / yaad rakhna (ki) X", "remember kar lo X", "note that X", also after "please", "MJ" or
  "can you", and in Devanagari ("याद रखना कि X"). Last: "X, yaad rakhna", "X, isko remember kar lo", "X, remember this"
  (an English request at the end needs a comma or full stop before it, and any request at the end needs at least three
  words before it). On its own ("remember this", "yaad rakhna") it keeps what the user said just before it: text chat
  passes the previous user message from the history window (`previous_user_message`), voice passes the previous turn.
- **A few plain statements with no request**: the primary/favourite/default browser, a language ("I prefer Hindi";
  only a real language name counts), the current project, a project's backend.

A question is never kept ("mera primary browser kya hai"), and the policy refuses credentials after any request.
Facts are stored as said, in whatever script they came in; the local embedding model is multilingual.

Known gaps: the model is not told whether a memory was saved (`chat.py` and `ws.py` drop the result), so it can say
"yaad rakhunga" when nothing was stored; voice only sees what Live's transcript says, so if it returns Hindi in a
wording the cues do not know nothing is stored (`VOICE_USER_SPEECH` in the session log shows the transcript); a fact
said in one voice call is used from the next call, because Live's system instruction is fixed at connect, and voice
injects only the top 5 memories (no query, so ranked by importance).

### 4.7 Fresh facts: MJ searches the web the way ChatGPT does (written 2026-09-26, not yet run)

Asked "latest gemini model konsa hai", MJ answered from what the model remembered (text chat) or said nothing useful
(voice), and never searched. Two separate faults:

- **Text chat:** the tool guidance said "general knowledge" needs no function, so a question about the latest version
  of anything was answered from stale training data. `TOOL_USE_GUIDANCE` now sends anything that can change or be
  newer than the training (latest, news, prices, scores, weather, "who is the current ...") and any fact the model is
  unsure of to `web__search` first, and keeps "settled general knowledge" answered directly; `TURN_REMINDER` says the
  same in a clause. The results reach the model through `outcome_text` (`mj/agent/outcome_text.py`): a list of title,
  snippet and address instead of raw JSON full of timings and scores. Whether the local model now searches when it
  should, and only then, is a measurement, and this touches the prompt every request carries (see the multi-turn
  warning in 4.5): run `uv run python scripts/check_tool_calling.py single --only fresh` and `--only settled`, then
  `all`. The new "fresh facts are searched, settled ones are not" section of that script has the cases.
- **Voice:** the answer to a tool call was only `result.summary`, and the agent loop's summary is the generic "All 1
  task step(s) completed and verified successfully.", so Live could run a search, a CPU reading or a volume query and
  never learn what it found. `execute_voice_tool_call` now puts what the tools reported in
  `AgentResult.metadata["outcome"]` (web addresses left out, 1500 characters at most) and `_tool_result_payload`
  hands it to Live as `result`. The voice `SYSTEM_INSTRUCTION` sends fresh or unsure questions to `web__search`, and
  says outright that naming other models is fine: it used to end "kisi aur company ya model ka naam mat lo", which a
  model can read as a ban on answering "latest Gemini model?".

`web.search` is DuckDuckGo (HTML, then the `duckduckgo_search` library) with a Wikipedia fallback. No window opens;
"browser mein search karo" still uses `browser.search` for a visible browser. Its answers are only as good as what
DuckDuckGo returns to this machine: if the results come back empty, or only Wikipedia pages, the next step is a search
backed by Google (Gemini's search grounding, which Live also supports next to function calling).

### 4.8 Voice Core: chest arcs, a fixed 3D orb and particle hills (written 2026-09-26, not yet seen)

The Voice Core figure (`apps/desktop/src/components/mj/mj-core.mjs`, the dashboard's "Voice Core" orb style) had random
"veins" on the chest, a flat 80-dot orb that the dashboard's state pill covered, and thin "wing" ridge lines on the
sides with gold lightning on them. All three were replaced, after the user drew what they wanted over screenshots of
mockups and sent a reference picture:

- **Chest arcs.** `arcCount` (default 3) nested arcs per side leave the base of the neck, sweep out over the chest and
  run down to the bottom, mirrored left and right. They are cubic curves built in `buildArcs` (rebuilt when `arcCount`,
  `arcSpread`, `arcCurve` or the body's shape changes; they scale with the shoulder width). Along each runs an electric
  streak: `arcLength` of the arc long (setting "Electric length", 0.05 to 1), brightest at its head, flowing toward the
  head while MJ listens or thinks and out toward the tip while it speaks, and sliding off the end before it returns.
  "Electric jitter" only wiggles the line. Like the old veins, the arcs grow in once the figure has formed and belong to
  the glow layer, so at idle they are off unless "Glow when idle" is raised. `veinColor` (labelled "Chest arcs")
  colours them.
- **Orb.** One sphere of `orbDots` dots (a Fibonacci lattice) turning in 3D on the centre line at `orbHeight` (default
  722, in scene units from the top of the 1280x800 scene; the scene is bottom-anchored, so 800 is the stage's bottom
  edge). It stays in one place; "Float" lets it drift and come nearer and farther. It turns faster while thinking and
  slower at idle, its size breathes with the voice level, and it fades out with the figure when MJ is offline. New
  `orbColor`, also set by the themes.
- **Hills.** The sides are glowing particle mountain ranges, built in `build()` (`hill`, `hillLines`), out to the edges
  of the scene: `hillLayers` (default 3) layers per side, the tallest at the back, each a jagged ridge (random peaks
  over a slope that climbs away from the body) with particles below it that thin out with depth (`hillDensity`), fold
  lines running down from the peaks, and a cyan ridge line on each layer (`hillGlow`). They lift with the voice: the
  ridge follows the audio spectrum and the depths hardly move (`fl`). They are ordinary particles, so they scatter and
  assemble with the figure; the ridge lines only show once it has formed. `wingH` kept its name (saved settings still
  apply) and is now their height, 0 hides them; `wingColor` (labelled "Hills") colours them. The shape chips (Slim, Broad, Tall) leave them alone (`PRESET_KEYS`). **The gold lightning on
  them is gone**, on the user's word ("remove the electric jitter near the hills"), and with it the `bolts`,
  `boltGlow` and `boltColor` settings, which no longer exist. An "outline lightning" idea (a gold line tracing the
  ridges) was mocked up and dropped.
- **The state pill moved.** The pill and its caption ("THINKING", "Waiting on the model") are React
  (`.dashboard-stage-status` in `DashboardPanel.tsx`), drawn above the canvas at the bottom centre, which is exactly
  where the orb stands. With this orb style `mj-orb.css` moves them to the top centre, just under the orb's own header
  (`top: 5rem`), keyed on a new `data-orb-style` attribute of the stage so it does not wait for the lazy chunk; the
  classic sphere is unchanged. To undo it, delete that one rule and lower "Orb height" so the orb clears the pill.
- **Body outline (written 2026-09-27, not yet seen).** The head/neck/shoulders were a dense particle fill with a
  brighter "rim" class near the edge implying a boundary; on the user's word ("make the human shape from a border
  line, not particles" - a blue line drawn over a screenshot, then a choice between "line + particles" and "line
  only") the fill and rim classes are gone, replaced by one traced outline: `build()` samples `halfW(y)` every 4 units
  from the top of the head to the bottom of the scene into `this.bodyLine`, and `frame()` strokes it as a single open
  path (up the left side, over the top of the head, down the right - the same two-pass soft-then-crisp stroke the
  hills' ridge line uses) in `rimColor`, fading in as the figure assembles. The face keeps its own small particle
  cluster under the face core light (`this.fig` now holds only that). `headW`/`headH`/`shoulderW`/... still define the
  shape; only how it is drawn changed.

No automated test covers the drawing: jsdom has no canvas, and the dashboard tests replace the engine with a stub. Not
run, so look at it on the PC (checklist section 26). The arcs' curve was fitted by eye to the user's red drawing; if it
is off, "Curve", "Spread" and "Arcs per side" are the knobs, and the numbers live in `buildArcs`. The hills were
mocked up on a plain canvas, where they were not additive: in the engine everything is drawn additively with bloom on
top, so they may come out brighter than the mockup; "Ridge glow", "Particle density" and the alpha table `HA` in
`frame()` are the knobs. The reference picture also shows things not built: a head drawn as contour lines with the
whole face orange, many thin blue arches on the chest, and gold lightning down the neck to a small knot at the bottom
centre.

---

## 5. Things that will bite you

### 5.1 Never leave a stray engine running

If any MJ engine is listening on 8765 that the desktop app did not spawn, the app used to
break completely: `/health` answers 200, so Tauri skipped spawning its own, but it kept
using a token that engine had never heard of - every authenticated call 401'd and the UI
said "Engine Offline" with no way to recover.

Fixed: Tauri now adopts the running engine's own token from `SESSION_TOKEN_PATH`, checking
**both** likely locations and validating each against the live engine before trusting it.
On the machine this was diagnosed on, the workspace-root token file was a day old and
401'd while the one under `apps/mj-engine/data/` was live.

Still: if you start an engine by hand for testing, kill it when you are done. Killing by
`CommandLine` filter is unreliable on Windows - some processes return no command line, so
they survive the filter. Check `netstat -ano | grep 8765` and kill by PID.

### 5.2 Wake word

Four pretrained phrases plus `hey_mj`, which was trained for this project (8,000 synthetic
samples, 50,000 steps, on a GPU via WSL2 - the training tooling is Linux-only; only the
resulting `.onnx` runs on Windows). Measured: 10/10 detection on fresh voices, 0 false
positives. The model is committed at `apps/mj-engine/mj/voice/models/hey_mj.onnx`.

Always-on listening is **off by default** and must be enabled in Settings.

### 5.3 The dashboard's `three` chunk loads once, at launch, and stays loaded

`three` is lazy-loaded, so it costs ~2KB at startup and pulls a 130KB gzipped chunk in
shortly after launch, when `DashboardPanel` first mounts. Since §4.3, the dashboard is the
app's only screen and is never unmounted, so this happens exactly once per session rather
than on every open - there is no closed state to return the cost to. The animation is a
per-particle CPU loop that keeps running for as long as the window is visible.

Each mount creates and owns its own `<canvas>`: a WebGL canvas cannot hand out a second
context, so reusing one React-rendered canvas meant a second open drew nothing.

A `PanelErrorBoundary` wraps the dashboard and the sphere separately: if either fails to
render, the failure shows as text on screen instead of an empty panel that looks identical
to a working one doing nothing.

### 5.4 The microphone can be refused from outside the app: "Could not start audio source"

Voice mode and the wake word listen through the browser's `getUserMedia`, which in the desktop
app is Microsoft's WebView2 runtime (`msedgewebview2.exe`), not Edge. On the managed laptop this
failed with `NotReadableError: Could not start audio source` in every WebView2 host (MJ's own
window, and a stand-alone test host built for the purpose), while Edge, running the same page on
the same origin against the same microphone, opened it 7 times out of 7 (MJ's exact constraints,
and the wake, voice and orb streams at once). Windows privacy was Allow everywhere and no policy
blocked it; what differed was the program. The laptop runs Kaspersky Endpoint Security, whose
audio-stream protection lets only Trusted programs receive audio and blocks the rest without any
error, and `msedgewebview2.exe` lives in a versioned folder that changes with every runtime update,
so after an update it is a new program to it. That cause fits everything seen but was not
confirmed: the rules cannot be read from outside.

- Changing the constraints or retrying cannot fix it. The program has to be allowed in the
  security software (every version of `C:\Program Files (x86)\Microsoft\EdgeWebView\Application\*\msedgewebview2.exe`),
  and MJ restarted. New Teams uses the same runtime and is affected the same way.
- What MJ does now (`services/microphone.ts`): the Voice panel says which of four things happened
  (blocked, no microphone, could not start, no media API) and what to do about it, keeps the
  browser's own wording underneath, and calls a failed connection to the voice service a connection
  error rather than a microphone one. It also releases the microphone when the connection fails
  after it was opened; it used to stay live behind the error message.
- To tell this from an MJ bug: run the same `getUserMedia` calls in Edge and in a WebView2 host.
  Edge working while every WebView2 host fails means the program is being refused, not the app.
- Not done: the wake word still fails silently (it swallows the error, so the header just shows
  it is not listening); and capturing the microphone outside WebView2 (Rust or the engine) as a
  way round, which would probably meet the same refusal in `mj-desktop.exe` or `python.exe`.

### 5.5 A slow voice reply: read the session log before changing anything

Voice is Gemini Live (`gemini-2.5-flash-native-audio-latest`), so the time from "stopped talking" to the first audio is
the end-of-speech wait (`silence_duration_ms`, 200 ms here) plus the network plus the model. Expect roughly a second,
not 300 ms; a reply well beyond that is worth chasing. The engine already writes what is needed to `logs/session.log`
(relative to where the engine runs, the repo root):

- `VOICE_REPLY_LATENCY` - seconds from the last words Live heard to the first reply audio.
- `VOICE_TOOL_CALL` (with `seconds_after_last_user_speech` when known) and `VOICE_TOOL_RESULT ... seconds=` - when Live
  asked for a tool and how long MJ took to run it; `VOICE_POST_TOOL_LATENCY` - how long Live then took to start speaking
  about the result.
- `VOICE_AUDIO_RATE`, every 5 s - `window_bytes_per_sec` against `expected` (32000), `max_gap_ms` (the longest wait
  between two microphone chunks; about 85 ms is normal at 48 kHz) and `max_send_ms`. A rate under `expected`, or a gap of
  hundreds of milliseconds, means the desktop page delivers its microphone late. The likely suspects, not yet measured:
  capture is a `ScriptProcessorNode`, which runs on the page's main thread, and `pnpm tauri dev` is an unoptimised
  build under React StrictMode with the particle sphere animating. A large `max_send_ms` means handing audio to Live is
  slow. `peak` and `loud_chunks` show whether room noise could be keeping end-of-speech from being detected.
- `VOICE_TURN_TOKENS` - tokens in the whole conversation. It starts at the size of the 51 tool declarations (~15k
  tokens according to `llm_tools.py`; the 19-tool text-chat catalogue is about 9.6k characters) and grows with
  everything said.

**What the first real log showed (2026-09-26, a PC, earbuds, every session slow from its first minute).** The path to
Google was healthy: 32.1 to 32.2 KB/s against 32000, `max_gap_ms` 165 to 252, `max_send_ms` 0 to 2, so not a busy page,
not a late microphone, not the hand-over to Live; tokens stayed at 4.3k to 5.0k. But `VOICE_REPLY_LATENCY` (1.1 s and
1.9 s) only counted from Live's last *transcript*, and the transcripts themselves were late: the loud audio windows at
20:43:32 and 20:44:34 were transcribed at 20:44:22 and 20:45:39, 47 s and 64 s later, and the session then died with
`1011 None. Internal error occurred.` right after a `<noise>` transcript, about five minutes in. So the wait is in Live
(or the connection to it), before the first word is heard, and the old lines could not show it. Added in response:

- `VOICE_REPLY_LATENCY` now also has `seconds_after_speech_end`, counted from the last speech-like sound the audio pump
  heard (a chunk peaking over `TURN_SPEECH_PEAK`, 2000), which is what the user really waits; `VOICE_USER_SPEECH_LAG` -
  the same count up to Live's first transcript of a turn; `VOICE_LIVE_VAD` - what Live's own voice activity detection
  says (start or end, and `audio_offset` in the audio stream) next to how far into the session it said so, if the API
  sends it at all; `VOICE_SESSION_FAILED` - the exception, the seconds the session lived and the tokens it had carried
  (until now a dead session left nothing in the log, only in the UI).
- The first experiment, on by default: 0.8 s after the speech-like sound stops, the pump sends
  `audio_stream_end=True`, "the stream has paused", so that Live answers what it has instead of waiting for its own
  decision; the stream simply carries on, which reopens it (`VOICE_FLUSH quiet_ms=...` in the log). Switch it off with
  `VOICE_FLUSH_AFTER_SPEECH=false` in `.env`. Read it as: after a `VOICE_FLUSH`, `VOICE_USER_SPEECH_LAG` should be a
  second or two. If it is still tens of seconds, the wait is not Live's end-of-speech decision, and the next
  experiments are another model (`AI_VOICE_MODEL=gemini-3.8-live`, opt-in, no `thinking_config` is sent to a Gemini 3
  model) and, for the 1011, reconnecting with Live's session resumption - neither is built.

Still not measured, so not changed: whether fewer tool declarations, a smaller chunk size or context compression moves
these numbers. They are experiments to run against these lines, not fixes.

---

## 6. Conventions that are enforced by review, not by tooling

- **Commit only relevant files.** Never `git add -A`; `.claude/` in particular stays out.
- **Scan staged diffs for secrets before committing.**
- **New work lands on `demo` first.** `main` only on explicit instruction.
- **Give an RCA after fixing a bug** - the cause, not just the change.
- **Prove behaviour at runtime.** Do not infer from source, and do not inflate results. If
  a test passes whether or not the code works, it is not a test: several in this codebase
  were caught that way by deliberately breaking the code and confirming the test fails.

---

## 7. Setup quick reference

```bash
pnpm install                 # workspace deps
uv sync --all-packages       # python deps
pnpm tauri dev               # run the desktop app (spawns the engine itself)
```

Other scripts, all defined at the repo root and run from there:
`dev:desktop` (Vite only, no Tauri shell), `build:desktop`, `test:desktop`, `typecheck`.

The engine resolves `.env` and `data/mj.db` against its working directory, which is why
Tauri launches it from the repo root. AI provider keys are set in-app (Settings) and
written through to `.env`.
