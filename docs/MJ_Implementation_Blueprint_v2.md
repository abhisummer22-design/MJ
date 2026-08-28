# MJ — Technical Implementation Blueprint

## 1. Purpose

This document converts the MJ FRD/SRD and architecture baseline into concrete implementation units.

The project must be built incrementally. Do not ask an AI coding agent to implement all MJ capabilities in one generation.

The implementation contract is:

**Design → Implement → Build → Run → Manual Test → Automated Test → Fix → Verify → Commit**

---

# 2. Repository Layout

```text
MJ/
├── apps/
│   ├── desktop/
│   │   ├── src/
│   │   │   ├── app/
│   │   │   ├── components/
│   │   │   ├── features/
│   │   │   ├── hooks/
│   │   │   ├── services/
│   │   │   ├── state/
│   │   │   └── types/
│   │   └── src-tauri/
│   │
│   └── mj-engine/
│       ├── mj/
│       │   ├── api/
│       │   ├── core/
│       │   ├── reasoning/
│       │   ├── ai/
│       │   ├── memory/
│       │   ├── tasks/
│       │   ├── tools/
│       │   │   ├── system/
│       │   │   ├── browser/
│       │   │   ├── web/
│       │   │   └── gmail/
│       │   ├── security/
│       │   ├── voice/
│       │   ├── verification/
│       │   ├── observability/
│       │   └── main.py
│       └── tests/
│
├── packages/
│   ├── shared-types/
│   └── api-contracts/
│
├── infrastructure/
│   ├── tailscale/
│   └── self-hosted-ai/
│
├── docs/
├── scripts/
├── .env.example
├── pyproject.toml
├── pnpm-workspace.yaml
└── README.md
```

---

# 3. Phase 0 Implementation

## 3.1 Step 0.1 — Repository Bootstrap

Create:

```text
apps/desktop
apps/mj-engine
packages/shared-types
packages/api-contracts
docs
scripts
infrastructure
```

Add root:

```text
pyproject.toml
pnpm-workspace.yaml
README.md
.env.example
.gitignore
```

---

## 3.2 Step 0.2 — Python Engine

Use:

- Python 3.11+
- uv
- FastAPI
- Uvicorn
- Pydantic
- Pydantic Settings
- httpx
- pytest

Create:

```text
mj/main.py
mj/api/
mj/core/
mj/ai/
```

Minimum running endpoint:

```text
GET /health
```

Acceptance:

```text
curl http://127.0.0.1:<port>/health
```

returns a valid health response.

---

# 4. Step 0.3 — Tauri + React

Create Tauri 2 desktop application.

Install/configure:

- React.
- TypeScript.
- Vite.
- Tailwind.
- Zustand.
- TanStack Query.
- Vitest.

First UI:

```text
MJ
├── Chat panel
├── Input
├── Send button
├── Connection indicator
└── Error area
```

Do not implement full visual polish yet.

---

# 5. Step 0.4 — Local API Contract

Define shared schemas:

```text
UserInput
ChatMessage
AIResponse
ErrorEvent
HealthStatus
```

Example:

```json
{
  "session_id": "session-id",
  "input_type": "text",
  "text": "Hello MJ"
}
```

---

# 6. Step 0.5 — Self-Hosted AI Adapter

Implement:

```text
mj/ai/interface.py
mj/ai/adapters/self_hosted.py
```

Interface:

```text
generate()
stream()
health_check()
get_model_info()
```

Configuration:

```text
AI_BASE_URL
AI_API_KEY
AI_MODEL
AI_TIMEOUT
AI_MAX_RETRIES
```

HTTP flow:

```text
MJ Engine
→ Tailscale address
→ OpenAI-compatible endpoint
→ model
→ response
```

---

# 7. Step 0.6 — API Key Security

Requirements:

- Backend only.
- Environment variable in development.
- Secure local storage for persisted credentials where appropriate.
- Never return key in API response.
- Never log key.
- Never place key in React code.

Add secret redaction to logs.

---

# 8. Step 0.7 — Chat Request Pipeline

Implement:

```text
POST /chat
```

Flow:

```text
UI
→ FastAPI
→ Orchestrator
→ AI Provider
→ Response
→ UI
```

At this stage no real system tools are required.

---

# 9. Step 0.8 — WebSocket

Create:

```text
/ws
```

Support:

```text
USER_INPUT
TEXT_DELTA
ERROR
TASK_CREATED
TASK_COMPLETED
```

First streaming acceptance:

```text
User sends text
→ UI receives token/event stream
→ final response displayed
```

---

# 10. Step 0.9 — Health and Failure States

Implement status:

```text
AI_ONLINE
AI_OFFLINE
AI_AUTH_FAILED
AI_TIMEOUT
TAILSCALE_UNAVAILABLE
```

MJ must not freeze the UI while waiting for AI.

Use bounded timeout/retry.

---

# 11. Phase 0 Tests

Manual:

1. Launch backend.
2. Launch frontend.
3. Connect to AI.
4. Send hello.
5. Send Hindi.
6. Send Hinglish.
7. Stop AI server.
8. Confirm error is shown.
9. Restart AI server.
10. Confirm recovery.

Automated:

```text
GET /health
POST /chat
AI adapter
AI timeout
AI auth failure
WebSocket events
```

Phase 0 is complete only when all pass.

---

# 12. Phase 1 — Reasoning, Memory, Task Engine

## Step 1.1 — Data Models

Define:

```text
Session
Conversation
Message
Intent
ReasoningDecision
Task
TaskStep
ToolCall
ToolResult
Memory
Confirmation
```

---

## Step 1.2 — SQLite

Use:

- SQLite.
- SQLAlchemy.

Initial tables:

```text
sessions
conversations
messages
tasks
task_steps
memories
tool_executions
confirmations
settings
audit_events
```

---

## Step 1.3 — Context Manager

Implement:

```text
get_session_context()
get_task_context()
get_recent_messages()
```

Context must be bounded.

---

# 13. Step 1.4 — Intent Analyzer

Implement structured intent classification.

Example:

```text
"Notepad kholo"
→ SYSTEM_TOOL

"Latest news batao"
→ WEB_SEARCH

"AIQA ka context yaad hai?"
→ MEMORY_LOOKUP
```

---

# 14. Step 1.5 — Reasoning Engine

Create:

```text
reasoning/
├── reasoner.py
├── decision.py
├── intent.py
└── confidence.py
```

Reasoning output:

```text
goal
intent
entities
context_required
memory_required
decision
tools
plan
risk
confirmation
verification
failure_strategy
```

Do not store hidden chain-of-thought. Persist only structured operational reasoning metadata needed for execution, debugging, and auditability.

---

# 15. Step 1.6 — Tool Registry

Implement registration mechanism.

Every tool:

```text
name
schema
permission
execute
verify
timeout
```

Example:

```text
system.open_application
system.create_folder
web.search
```

---

# 16. Step 1.7 — Permission Engine

Create:

```text
security/permissions.py
security/confirmation.py
security/secrets.py
```

Tool request:

```text
validate
→ classify risk
→ confirmation?
→ execute
```

---

# 17. Step 1.8 — Task State Machine

Implement transitions explicitly.

Example:

```text
CREATED → PLANNING
PLANNING → RUNNING
RUNNING → VERIFYING
VERIFYING → COMPLETED
```

Confirmation:

```text
RUNNING
→ AWAITING_CONFIRMATION
→ RUNNING
```

Cancellation:

```text
ANY ACTIVE
→ CANCELLED
```

---

# 18. Step 1.9 — Memory

Implement structured memory first.

Functions:

```text
remember()
retrieve()
search()
update()
forget()
```

Do not introduce vector storage until basic memory behavior is stable.

---

# 19. Phase 1 Acceptance Tests

Examples:

```text
"Notepad kholo"
→ correct system intent

"Latest news batao"
→ web decision

"Usme search karo"
→ uses valid context or asks clarification

"Rahul ko mail bhejo"
→ Gmail/high-risk route + confirmation
```

No tool should execute directly from raw model text.

---

# 20. Phase 2 — Windows System Tools

Implement one tool at a time.

Order:

```text
2.1 open_application
2.2 find_application
2.3 create_folder
2.4 search_file
2.5 set_volume
2.6 get_volume
2.7 set_brightness
2.8 process_list
2.9 system_info
2.10 close_application
2.11 window_control
```

Each tool gets:

```text
unit test
integration test
manual test
verification test
```

---

# 21. Application Tool

Flow:

```text
Intent
→ system.open_application
→ Resolve application
→ Permission
→ Launch
→ Verify process/window
→ ToolResult
```

Do not report success until verification.

---

# 22. Filesystem Tool

Flow:

```text
User path
→ Resolve path
→ Validate path
→ Permission
→ Action
→ Verify
→ Result
```

Destructive operations require HIGH risk.

---

# 23. System Control Tool

Volume:

```text
validate 0–100
→ set
→ read actual value
→ verify
```

Brightness:

```text
validate range
→ set where supported
→ verify where possible
```

---

# 24. Process Tool

Implement:

```text
list_processes()
rank_by_cpu()
rank_by_memory()
```

Return structured records to the reasoning layer.

---

# 25. Phase 2 Acceptance

Manual golden tests:

```text
Notepad kholo
My Computer kholo
Downloads mein MJ folder banao
Volume 30% karo
Brightness reduce karo
Heavy processes batao
Notepad band karo
```

---

# 26. Phase 3 — Web + Browser

## Step 3.1 — Web Search Adapter

```text
WebSearchProvider
```

Use provider adapters.

Test:

```text
latest/current query
normal knowledge query
explicit web search
provider failure
```

---

## Step 3.2 — Browser Session Manager

Own:

```text
browser
context
page
tabs
current_url
session_state
```

---

## Step 3.3 — Browser Tools

Implement:

```text
browser.open
browser.navigate
browser.search
browser.type
browser.click
browser.scroll
browser.back
browser.forward
browser.close_tab
```

---

## Step 3.4 — Observation

After browser action:

```text
action
→ page state
→ extract relevant observation
→ verification
```

---

# 27. Phase 3 Golden Test

```text
"YouTube kholo"
→ open/verify

"Arijit Singh search karo"
→ type/search/verify

"Pehla relevant result chalao"
→ inspect/click/verify

"Scroll karo"
→ scroll/verify
```

---

# 28. Phase 4 — Gmail

## Step 4.1 — OAuth

Implement:

```text
GmailAuth
TokenStore
GmailService
```

Scopes must be minimal for the actual functionality.

---

## Step 4.2 — Read/Search/Filter

Tools:

```text
gmail.read
gmail.search
gmail.filter
gmail.summarize
```

---

## Step 4.3 — Draft

```text
compose
→ recipient validation
→ subject
→ body
→ draft
```

---

## Step 4.4 — Send

```text
draft
→ risk check
→ confirmation
→ send
→ API verify
→ response
```

---

# 29. Phase 4 Golden Test

```text
Aaj ke unread emails batao
GitHub ke emails search karo
AIQA ke emails filter karo
Meeting email draft karo
Send karne se pehle confirmation
```

---

# 30. Phase 5 — Voice

## Step 5.1 — Voice Provider Interface

```text
VoiceProvider
STTProvider
TTSProvider
```

Primary real-time provider:

```text
Gemini Live / configurable provider
```

Fallback:

```text
faster-whisper
Piper
```

---

# 31. Step 5.2 — Audio Pipeline

```text
Microphone
→ VAD
→ STT/Realtime provider
→ USER_INPUT
→ MJ Engine
→ Response
→ TTS/Realtime audio
→ Speaker
```

---

# 32. Step 5.3 — Interruption

```text
TTS speaking
→ detect speech
→ INTERRUPT
→ cancel audio
→ update task
→ capture new command
→ execute
→ resume/pause/cancel old task
```

---

# 33. Step 5.4 — Voice Quality

Test:

- Hindi.
- Hinglish.
- English.
- Fast speech.
- Slow speech.
- Background noise.
- User interruption.
- Long response.
- Short response.
- Provider disconnect.

---

# 34. Phase 6 — Advanced Personal AI

Implement:

1. Semantic memory.
2. Memory relevance ranking.
3. Advanced planner.
4. Task pause/resume.
5. Restart recovery.
6. Preference management.
7. Proactive assistance with explicit user controls.
8. Always-on optimization.
9. Final UI/UX polish.
10. Performance optimization.

---

# 35. Provider Adapter Strategy

Required adapters:

```text
ai/
├── interface.py
└── adapters/
    ├── self_hosted.py
    └── future.py

voice/
├── interface.py
├── primary/
└── fallback/
```

Changing a provider must not require changes to:

```text
orchestrator
tools
memory
task engine
UI contracts
```

---

# 36. Code Quality Rules

Use:

- Type hints.
- Pydantic.
- Ruff.
- MyPy where appropriate.
- ESLint.
- Prettier.
- Small focused modules.
- Explicit interfaces.
- Structured errors.
- Tests with every tool.

Avoid:

- Giant orchestrator files.
- Global mutable state.
- Direct UI-to-system execution.
- Raw shell execution from AI.
- Vendor lock-in.
- Unbounded retries.
- Silent exception swallowing.

---

# 37. Logging

Use structured JSON logs.

Every request should carry:

```text
request_id
session_id
task_id
correlation_id
```

Log:

- Start.
- End.
- Duration.
- Tool.
- Result.
- Verification.
- Error.

Never log secrets.

---

# 38. Manual Testing Rule

Testing starts from Phase 0.

Every step:

```text
Implement
→ Build
→ Run
→ Manual Test
→ Automated Test
→ Fix
→ Retest
→ Commit
```

Never wait until Phase 6 to discover a foundational issue.

---

# 39. Commit Strategy

Recommended:

```text
feat(core): bootstrap FastAPI engine
feat(ai): add self-hosted provider
feat(api): add chat endpoint
feat(ws): add streaming events
feat(reasoning): add decision engine
feat(memory): add SQLite memory
feat(system): add application tool
feat(browser): add Playwright manager
feat(gmail): add OAuth integration
feat(voice): add streaming voice
```

Do not combine unrelated phases into one huge commit.

---

# 40. Definition of Done

A feature is done only when:

- Code implemented.
- Type/validation checks pass.
- Unit tests pass.
- Integration tests pass where applicable.
- Manual test passes.
- Verification works.
- Error path is tested.
- Logs are safe.
- Documentation is updated.
- Git commit created.
