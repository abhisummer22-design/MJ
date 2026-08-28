# MJ — Development Guide & Phase-by-Phase Roadmap

## 1. Development Philosophy

MJ will be developed as a controlled, testable desktop system.

Primary rule:

**Do not build the whole assistant at once.**

Build one vertical slice at a time.

For every step:

```text
Requirement
↓
Design
↓
Implementation
↓
Build
↓
Run
↓
Manual Test
↓
Automated Test
↓
Bug Fix
↓
Verification
↓
Commit
```

---

# 2. Seven-Phase Development Model

```text
Phase 0
Foundation + Self-Hosted AI
        ↓
Phase 1
Reasoning + Memory + Task Engine
        ↓
Phase 2
Windows System Control
        ↓
Phase 3
Web Search + Browser Automation
        ↓
Phase 4
Gmail
        ↓
Phase 5
Voice + Barge-In + Natural Interaction
        ↓
Phase 6
Advanced Personal AI + Always-On + Final UI
```

---

# 3. Development Environment

Target:

- Windows 10/11 x64.

Recommended:

- Python 3.11+
- uv
- Node.js 20+ LTS
- pnpm
- Rust stable
- Tauri 2
- Tailscale
- Visual Studio C++ Build Tools when native dependencies require them.

---

# 4. Phase 0 — Foundation

## Goal

Create the smallest complete MJ vertical slice:

```text
React/Tauri
→ FastAPI
→ MJ Orchestrator
→ Self-hosted AI through Tailscale
→ Response
→ UI
```

## Step 0.1

Create repository layout.

## Step 0.2

Initialize Python engine.

## Step 0.3

Initialize Tauri + React.

## Step 0.4

Create `.env.example`.

## Step 0.5

Create FastAPI `/health`.

## Step 0.6

Create AI provider interface.

## Step 0.7

Connect self-hosted AI endpoint.

## Step 0.8

Validate API key.

## Step 0.9

Implement `/chat`.

## Step 0.10

Implement WebSocket.

## Step 0.11

Create basic chat UI.

## Step 0.12

Implement timeout/retry/error states.

## Step 0.13

Write Phase 0 tests.

## Phase 0 Exit

Text chat reliably works end-to-end.

---

# 5. Phase 1 — Reasoning + Memory + Task Engine

## Goal

Turn MJ from a chat client into an agent core.

## Steps

### 1.1 Database

Create SQLite schema.

### 1.2 Conversation

Persist sessions/conversations/messages.

### 1.3 Context

Implement bounded conversation context.

### 1.4 Memory

Implement structured persistent memory.

### 1.5 Intent

Implement intent classification.

### 1.6 Reasoning

Implement structured reasoning decision.

### 1.7 Tool Schema

Create common tool contract.

### 1.8 Tool Registry

Register tools centrally.

### 1.9 Permissions

Implement LOW/MEDIUM/HIGH.

### 1.10 Confirmation

Implement approval/rejection flow.

### 1.11 Task State

Implement task state machine.

### 1.12 Planner

Support sequential multi-step plans.

### 1.13 Verification

Create generic verification interface.

### 1.14 Failure Strategy

Support:

```text
retry
alternative
ask_user
fail
cancel
```

## Phase 1 Exit

MJ can reason about a request and produce a safe, structured execution decision.

---

# 6. Phase 2 — Windows System Control

## Goal

Allow MJ to operate the user's authorized Windows environment.

## Development Order

### 2.1 Application Launch

Start with:

- Notepad.
- File Explorer.
- Calculator.
- Browser.

### 2.2 Application Discovery

Search available applications.

### 2.3 Folder Creation

Create folders in safe/user-resolved paths.

### 2.4 File Search

Find files/folders.

### 2.5 Volume

Set/get/mute volume.

### 2.6 Brightness

Set/get brightness where supported.

### 2.7 Process Monitoring

Get CPU/RAM/process data.

### 2.8 Window Control

Close/switch supported windows.

### 2.9 Verification

Every system action needs result verification.

## Phase 2 Exit

User can successfully execute common Windows commands through MJ.

---

# 7. Phase 3 — Web Search + Browser

## Goal

Allow MJ to work with the web.

### 3.1 Web Search

Implement provider interface.

### 3.2 Search Decision

MJ decides whether current/external information is required.

### 3.3 Browser Manager

Build Playwright session management.

### 3.4 Navigation

Open/navigate URLs.

### 3.5 Search

Type search queries.

### 3.6 Interaction

Click/type/scroll.

### 3.7 Tabs

Manage supported tabs.

### 3.8 Page Observation

Read relevant DOM/page state.

### 3.9 Verification

Verify URL/page/result.

### 3.10 YouTube

Build golden workflow:

```text
YouTube
→ search
→ inspect
→ select
→ play
→ verify
```

## Phase 3 Exit

MJ can execute controlled multi-step web workflows.

---

# 8. Phase 4 — Gmail

## Goal

Make MJ a personal email assistant.

### 4.1 OAuth

Connect Gmail account.

### 4.2 Token Storage

Securely store authorization data.

### 4.3 Inbox

Read messages.

### 4.4 Search

Search by sender/keyword/date.

### 4.5 Filters

Unread/important/attachment/project.

### 4.6 Summaries

Summarize long messages.

### 4.7 Draft

Create new email/reply draft.

### 4.8 Confirmation

Require approval for send where policy requires.

### 4.9 Send

Use Gmail API.

### 4.10 Verification

Verify service response.

## Phase 4 Exit

MJ can securely read/search/filter/draft and confirmed-send Gmail messages.

---

# 9. Phase 5 — Voice

## Goal

Make voice the preferred interaction experience.

### 5.1 Provider Interface

Define voice provider abstraction.

### 5.2 Primary Voice

Integrate real-time voice provider such as Gemini Live.

### 5.3 Local Fallback

Integrate:

- faster-whisper.
- Piper.

### 5.4 VAD

Detect user speech.

### 5.5 Streaming

Implement real-time audio flow.

### 5.6 Barge-In

Stop/cancel speaking when user interrupts.

### 5.7 Task Interruption

Preserve task state.

### 5.8 Natural Voice

Tune response length, pacing, language and conversational behavior.

### 5.9 Voice Errors

Handle disconnected provider and unavailable microphone.

## Phase 5 Exit

MJ can interact naturally through voice and can be interrupted without losing task state.

---

# 10. Phase 6 — Advanced Personal AI

## Goal

Move from a functional assistant toward a mature personal assistant.

### 6.1 Semantic Memory

Introduce vector retrieval when needed.

### 6.2 Memory Ranking

Retrieve only useful memories.

### 6.3 Advanced Planning

Support more complex tasks.

### 6.4 Pause/Resume

Recover tasks after interruption.

### 6.5 Restart Recovery

Restore persistent active task state where practical.

### 6.6 Preferences

Let user control communication and workflow preferences.

### 6.7 Proactive Assistance

Only with explicit user control.

### 6.8 Always-On

Wake word and background optimization.

### 6.9 Final UI/UX

Use the established UI/design workflow to polish:

- Chat.
- Voice.
- Task progress.
- Memory.
- Gmail.
- Settings.
- System activity.
- Error states.

### 6.10 Performance

Reduce CPU/RAM usage, optimize startup and background behavior.

## Phase 6 Exit

Full system E2E tests pass and the assistant is stable as a resident desktop application.

---

# 11. Testing Strategy

Testing begins in Phase 0.

## Test Levels

```text
Unit
↓
Integration
↓
API
↓
Component
↓
E2E
↓
Manual Real-World
```

## Backend

pytest.

## Frontend

Vitest.

## Browser/E2E

Playwright.

## API

pytest + httpx.

---

# 12. Golden Test Matrix

| Area | Golden Test |
|---|---|
| AI | Basic question |
| Language | Hindi/Hinglish/English |
| System | Notepad kholo |
| Files | Downloads folder banao |
| Audio | Volume 30% |
| Processes | Heavy process batao |
| Web | Latest news |
| Browser | YouTube search/play |
| Gmail | Unread important mail |
| Memory | Previous fact recall |
| Reasoning | Correct tool decision |
| Confirmation | Email send approval |
| Interruption | Stop speaking + new command |
| Recovery | Resume after failure |
| Security | Secret never reaches UI/log |

---

# 13. Manual Testing Checklist Per Step

```text
[ ] Build passes
[ ] App starts
[ ] Happy path works
[ ] Invalid input tested
[ ] Timeout tested
[ ] Permission tested
[ ] Verification tested
[ ] Failure state tested
[ ] UI state tested
[ ] Logs checked for secrets
[ ] Test results recorded
```

---

# 14. Phase Exit Gate

A phase cannot be marked complete unless:

```text
Code complete
+
Tests pass
+
Manual golden tests pass
+
Error paths tested
+
Security checks pass
+
Documentation updated
+
Git commit created
```

---

# 15. Antigravity Development Rules

Antigravity should receive one bounded implementation task at a time.

Correct:

```text
"Implement Phase 0 Step 0.1 repository bootstrap."
```

Then:

```text
"Implement Step 0.2 FastAPI engine."
```

Incorrect:

```text
"Build the complete MJ assistant with all features."
```

After every task, require:

- Files changed.
- Why each file changed.
- Build command.
- Test command.
- Test result.
- Remaining issues.
- No unrelated refactors.

---

# 16. Skill Usage Strategy

## UI/UX

Use design skills during UI phases:

- Canva for visual design/assets/wireframes.
- Impeccable for UI refinement/design guidance.

Do not let UI design introduce backend logic into the frontend.

## Backend

Use skills relevant to:

- Python.
- FastAPI.
- AsyncIO.
- Pydantic.
- SQLite/SQLAlchemy.
- AI provider integration.
- Security.

## Later phases

Add skills for:

- Windows automation.
- Playwright.
- Gmail/OAuth.
- Voice/STT/TTS/VAD.
- Advanced agent reasoning.

---

# 17. Recommended Daily Development Loop

```text
Pick ONE step
↓
Read requirement
↓
Ask Antigravity for implementation
↓
Review generated changes
↓
Run build
↓
Run tests
↓
Manual test
↓
Fix
↓
Commit
↓
Start next step
```

---

# 18. Bug Handling

When a bug appears:

```text
Reproduce
↓
Identify failing layer
↓
Create minimal fix
↓
Add regression test
↓
Retest original case
↓
Run affected suite
↓
Commit
```

Never solve an architecture problem with a random frontend workaround.

---

# 19. Architecture Integrity Rules

Never:

- Put system-control logic in React.
- Put Gmail secrets in UI.
- Give AI unrestricted shell execution.
- Bypass Tool Registry.
- Bypass Permission Engine.
- Skip verification.
- Add a heavy infrastructure service without a concrete need.
- Add a new provider directly into the orchestrator.
- Mark a phase complete without manual testing.

---

# 20. Final Development Sequence

```text
PHASE 0
Foundation
      ↓
Working text assistant
      ↓
PHASE 1
Reasoning + Memory + Task Engine
      ↓
Safe agent core
      ↓
PHASE 2
Windows
      ↓
System assistant
      ↓
PHASE 3
Web + Browser
      ↓
Web agent
      ↓
PHASE 4
Gmail
      ↓
Productivity assistant
      ↓
PHASE 5
Voice + Barge-In
      ↓
Voice-first assistant
      ↓
PHASE 6
Advanced Memory + Always-On + Final UX
      ↓
Mature Personal AI
```

---

# 21. Final Definition of MJ

The completed system is:

**A voice-first personal AI operating assistant that can understand, reason, remember, plan, act, observe, verify and naturally communicate across the user's authorized computer, browser, web and Gmail environment.**

The architecture remains:

**Tauri → React → FastAPI → MJ Orchestrator → Reasoning/Memory/Task/Security → Tool Registry → System/Browser/Web/Gmail → Verification → Response**

with the self-hosted AI reached through Tailscale and provider adapters keeping the system replaceable.
