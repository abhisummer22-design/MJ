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

Work done past the roadmap: a custom `hey_mj` wake word (trained locally). An activity
dashboard (a particle-sphere status screen) was also built, then removed at the user's
request after it turned out to open by default on every launch, which was not wanted -
see §4.1.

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
→ 1152 passed, 8 skipped

```bash
pnpm test:desktop && pnpm typecheck && pnpm build:desktop
```
→ 117 passed, typecheck clean, build clean (startup bundle ~73.7KB gzipped)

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

**Write async tests with an explicit `@pytest.mark.asyncio`.** The suite does this over 500
times; a batch of tests missed it once and broke CI while passing locally. To check before
pushing, run exactly what CI runs, from the repo root.

`mj/tests/manual/` drives real hardware (display brightness). Those tests are flaky inside
a full local run and pass in isolation; CI skips them (Windows-only guards on Linux).

---

## 4. Known open issues

### 4.1 The activity dashboard was tried and removed - do not casually rebuild it

A particle-sphere status screen was built, defaulted to opening on every launch, and the
user asked for it back out entirely rather than tuned. It is gone: the `dashboard/` and
`sphere/` component trees, the `three` dependency, the header button, and the
`PanelErrorBoundary` wrapper that existed only to support it.

Two things worth knowing if this is revisited:

- A real bug surfaced along the way and is worth remembering regardless of the dashboard's
  fate: a report that the header button "did nothing" turned out to be the button sitting
  directly beside refresh as a nearly identical small circular glyph (`◎` next to `↻`) -
  the user was clicking the wrong one. A second, independent trigger (a keyboard shortcut)
  is what proved that, faster than guessing from the code would have. When two controls are
  adjacent, similarly shaped, and one is reported as broken, suspect the wrong one is being
  pressed before suspecting the code.
- `three` pulled the startup bundle from ~75KB to ~207KB gzipped until it was lazy-loaded
  behind the panel. If a decorative or occasional-use screen needs a heavy dependency
  again, load it on demand from the first render, not eagerly - measure the bundle size
  before and after, the way this was caught.

### 4.2 `docs/SESSION_SHEET.md` is stale

It claims 501 backend / 47 frontend tests and was last touched 2026-08-29. The real numbers
are in §3. Either update it or delete it; leaving it is actively misleading.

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

---

## 6. Conventions that are enforced by review, not by tooling

- **Commit only relevant files.** Never `git add -A`; `.claude/` in particular stays out.
- **Scan staged diffs for secrets before committing.**
- **New work lands on `demo` first.** `main` only on explicit instruction.
- **Give an RCA after fixing a bug** - the cause, not just the change.
- **Prove behaviour at runtime.** Do not infer from source, and do not inflate results. If
  a test passes whether or not the code works, it is not a test: several in this codebase
  were caught that way by deliberately breaking the code and confirming the test fails.
- **A feature the user did not ask to keep gets removed cleanly, not patched around.**
  Gmail and the activity dashboard were both built, then both fully reverted on request -
  restoring shared files to their exact pre-feature state rather than leaving dead code or
  hidden toggles behind.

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
