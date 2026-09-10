# MJ — Handover

**As of:** commit `75bf584` on `main` and `demo` (identical), CI green on both jobs.

This is the state-of-the-project document. It is written for whoever picks MJ up next —
including a future session with no memory of this one — and it is deliberately blunt about
what is unfinished and what is only *probably* working.

---

## 1. What MJ is

A voice-first personal assistant for Windows 10/11. Monorepo:

| Path | What it is | Stack |
| --- | --- | --- |
| `apps/mj-engine` | The engine: reasoning, tools, memory, voice, Gmail | Python 3.12, FastAPI, `uv` |
| `apps/desktop` | The desktop app | Tauri 2 (Rust) + React 19 + Vite, `pnpm` |
| `docs/` | Roadmap, specs, setup guides | — |

The Rust side (`apps/desktop/src-tauri`) also owns the engine's lifecycle: it spawns the
Python process, hands it a session token, and probes it for readiness.

---

## 2. Roadmap status — all phases complete

Per `docs/MJ_Development_Roadmap_v2.md`, Phase 0 through Phase 6 was the whole plan. All of
it is implemented.

| Phase | Scope | State |
| --- | --- | --- |
| 0 | Foundation | Done |
| 1 | Reasoning, memory, task engine | Done |
| 2 | Windows system control | Done |
| 3 | Web search + browser | Done |
| 4 | Gmail | Done — see the caveat in §5 |
| 5 | Voice | Done |
| 6 | Advanced personal AI (6.1–6.10) | Done |

Work done past the roadmap: a custom `hey_mj` wake word (trained locally), and an activity
dashboard built on a particle sphere.

**There is no "next phase" defined.** Anything further is new scope.

---

## 3. Verification baseline

Run all three before believing anything works:

```bash
cd apps/mj-engine && uv run pytest -q
```
→ 1236 passed, 8 skipped

```bash
pnpm test:desktop && pnpm typecheck && pnpm build:desktop
```
→ 143 passed, typecheck clean, build clean

```bash
cd apps/desktop/src-tauri && cargo test
```
→ 5 passed

### The pytest trap that CI catches and local runs do not

`asyncio_mode = "auto"` lives in `apps/mj-engine/pyproject.toml`. pytest picks its rootdir
from its *arguments*, so:

- Running from `apps/mj-engine` finds that config → bare `async def` tests are collected.
- CI runs `uv run --package mj-engine pytest --ignore=apps/mj-engine/mj/tests/manual` from
  the **repo root** → that config is never read → strict mode → every unmarked coroutine
  test errors out.

**Write async tests with an explicit `@pytest.mark.asyncio`.** The suite already does this
536 times; a batch of Gmail tests missed it and broke CI while passing locally. To check
before pushing, run exactly what CI runs, from the repo root.

`mj/tests/manual/` drives real hardware (display brightness). Those tests are flaky inside
a full local run and pass in isolation; CI skips them (Windows-only guards on Linux).

---

## 4. Known open issues

### 4.1 The dashboard does not open in the user's Tauri window — UNRESOLVED

Clicking the **◎** header button does nothing in the user's running app. Everything that
could be checked from outside that window checks out:

- The same page served by *their own* dev server (`localhost:1420`) opens the dashboard
  correctly in a Chromium browser, with no console errors.
- A production build (`dist/`) served statically opens it correctly.
- Their dev server serves `ParticleSphere.tsx`, `DashboardPanel.tsx` and the pre-bundled
  `three` — all HTTP 200, so it is not a stale module graph on the server side.
- The ◎ button is present in their header, so their bundle *is* current.

Leading theory, not yet confirmed: their app has been open across all the edits, and HMR
applied the `AppShell` change (adding the button) without fully applying the `App.tsx`
change (which adds the `dashboardOpen` state and passes `onOpenDashboard`). A button whose
`onClick` prop is `undefined` does nothing and logs nothing — which matches the symptom
exactly. A full reload (Ctrl+R) or app restart would clear it.

**Next step:** get the WebView2 console (F12 in a dev build) from the failing window. Every
other angle has been exhausted from outside it.

### 4.2 Gmail needs a Google Cloud OAuth client — user action, not a bug

Phase 4 is complete in code but cannot connect until the user creates an OAuth client
(type: Desktop app) in the Google Cloud console and pastes the ID/secret into
Settings → Gmail. Nothing in MJ can do this on their behalf. Steps: `docs/gmail-setup.md`.

Until then MJ correctly reports email as an unavailable capability rather than pretending.

### 4.3 `docs/SESSION_SHEET.md` is stale

It claims 501 backend / 47 frontend tests and was last touched 2026-08-29. The real numbers
are in §3. Either update it or delete it; leaving it is actively misleading.

### 4.4 Gmail token storage is not encrypted at rest

`data/.gmail_token.json` holds a refresh token, written with `chmod 0o600`. That is a real
boundary on Linux/macOS; on Windows `chmod` only toggles the read-only flag, so what
protects it is the Windows user account. Real at-rest protection needs the OS keystore
(DPAPI). This is documented honestly in `mj/gmail/token_store.py` rather than papered over.

---

## 5. Things that will bite you

### 5.1 Never leave a stray engine running

If any MJ engine is listening on 8765 that the desktop app did not spawn, the app used to
break completely: `/health` answers 200, so Tauri skipped spawning its own, but it kept
using a token that engine had never heard of — every authenticated call 401'd and the UI
said "Engine Offline" with no way to recover.

Fixed in `75bf584`: Tauri now adopts the running engine's own token from
`SESSION_TOKEN_PATH`, checking **both** likely locations and validating each against the
live engine before trusting it. On the machine this was diagnosed on, the workspace-root
token file was a day old and 401'd while the one under `apps/mj-engine/data/` was live.

Still: if you start an engine by hand for testing, kill it when you are done. Killing by
`CommandLine` filter is unreliable on Windows — some processes return no command line, so
they survive the filter. Check `netstat -ano | grep 8765` and kill by PID.

### 5.2 Wake word

Four pretrained phrases plus `hey_mj`, which was trained for this project (8,000 synthetic
samples, 50,000 steps, on a GPU via WSL2 — the training tooling is Linux-only; only the
resulting `.onnx` runs on Windows). Measured: 10/10 detection on fresh voices, 0 false
positives. The model is committed at `apps/mj-engine/mj/voice/models/hey_mj.onnx`.

Always-on listening is **off by default** and must be enabled in Settings.

### 5.3 The dashboard is deliberately expensive-when-open and free-when-closed

`three` is lazy-loaded, so it costs ~2KB at startup and pulls a 130KB gzipped chunk only
when the panel is first opened. The animation is a per-particle CPU loop, so it runs only
while the panel is open **and** the window is visible.

Each mount creates and owns its own `<canvas>`: a WebGL canvas cannot hand out a second
context, so reusing one React-rendered canvas meant the second open drew nothing.

### 5.4 Sending email always requires confirmation

`gmail.send` is the only tool classified `EXTERNAL_COMMUNICATION` with
`confirmation_required=True`. Reading, searching, summarizing and drafting do not prompt —
a prompt in front of "check my email" trains the user to click through the one that
matters. Keyword routing can never resolve to `gmail.send`; composing falls through to the
planner so a model writes the message and `gmail.draft` saves it for approval.

---

## 6. Conventions that are enforced by review, not by tooling

- **Commit only relevant files.** Never `git add -A`; `.claude/` in particular stays out.
- **Scan staged diffs for secrets before committing.**
- **New work lands on `demo` first.** `main` only on explicit instruction.
- **Give an RCA after fixing a bug** — the cause, not just the change.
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
Tauri launches it from the repo root. AI provider keys and Gmail OAuth credentials are set
in-app (Settings) and written through to `.env`.
