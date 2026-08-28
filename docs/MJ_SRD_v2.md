# MJ — Software Requirements Document (SRD)

## 1. Document Information

| Field | Value |
|---|---|
| Product | MJ |
| Document | Software Requirements Document |
| Version | 2.0 |
| Target | Windows 10/11 x64 |
| Desktop | Tauri 2 |
| Frontend | React + TypeScript + Vite |
| Backend | Python + FastAPI |
| AI | OpenAI-compatible/self-hosted API |
| Network | Tailscale |
| Browser | Playwright |
| Database | SQLite initially |
| ORM | SQLAlchemy |
| Email | Gmail API + OAuth 2.0 |
| Voice | Real-time provider + faster-whisper/Piper fallback |
| CI/CD | GitHub Actions |

---

# 2. System Goals

The software shall implement the functional requirements in MJ FRD v2.0 as a modular local-first desktop system.

The system shall separate:

```text
Presentation
→ API / Transport
→ Orchestration
→ Intelligence
→ Memory
→ Security / Policy
→ Task Management
→ Tool Execution
→ External Adapters
→ Persistence / Observability
```

---

# 3. Reference Architecture

```text
┌──────────────────────────────────────────────────────────────┐
│                        Tauri Desktop                         │
│                 React + TypeScript + Vite                    │
│  Chat | Voice | Tasks | Memory | Gmail | Settings | Status  │
└───────────────────────────────┬──────────────────────────────┘
                                │
                       HTTP / WebSocket
                                │
┌───────────────────────────────▼──────────────────────────────┐
│                          FastAPI                             │
│        REST | WebSocket | Session | Validation               │
└───────────────────────────────┬──────────────────────────────┘
                                │
┌───────────────────────────────▼──────────────────────────────┐
│                       MJ ORCHESTRATOR                        │
│  Intent | Context | Reasoning | Decision | Planner | State  │
└──────┬────────────┬────────────┬────────────┬───────────────┘
       │            │            │            │
       ▼            ▼            ▼            ▼
   AI Provider    Memory      Security     Task Engine
       │                         │              │
       ▼                         │              │
 Tailscale / Self-hosted         └──────┬───────┘
                                        ▼
                                 Tool Registry
                              ┌───────┼────────┐
                              ▼       ▼        ▼
                           System  Browser   Gmail
                                    │
                                    ▼
                                Web Search
```

---

# 4. Technology Requirements

## 4.1 Desktop

Use Tauri 2 as the desktop shell.

Responsibilities:

- Launch application.
- Host frontend.
- Manage desktop lifecycle.
- Support background/resident behavior.
- Coordinate packaging.

## 4.2 Frontend

Use:

- React.
- TypeScript.
- Vite.
- Zustand.
- TanStack Query.
- Tailwind CSS.
- Zod for client validation where required.

Frontend must not contain:

- AI secrets.
- Gmail OAuth secrets.
- System-control implementation.
- Playwright logic.
- Memory retrieval logic.

---

# 5. Backend

Use Python + FastAPI.

Backend responsibilities:

- API.
- Sessions.
- Orchestration.
- Reasoning.
- Memory.
- Tool execution.
- Permissions.
- Task state.
- Integrations.
- Voice coordination.
- Verification.
- Observability.

Async execution shall be used for I/O-heavy workloads and cancellable tasks.

---

# 6. API Architecture

## REST

Use REST for:

```text
GET  /health
GET  /status
POST /chat
GET  /tasks
GET  /tasks/{task_id}
POST /tasks/{task_id}/pause
POST /tasks/{task_id}/resume
POST /tasks/{task_id}/cancel
GET  /memory
POST /memory
DELETE /memory/{memory_id}
GET  /settings
PUT  /settings
GET  /integrations/gmail/status
POST /integrations/gmail/connect
```

## WebSocket

Use WebSocket for:

```text
USER_INPUT
TEXT_DELTA
TASK_CREATED
TASK_UPDATED
TOOL_STARTED
TOOL_PROGRESS
TOOL_RESULT
CONFIRMATION_REQUESTED
CONFIRMATION_RESPONSE
INTERRUPT
VOICE_STARTED
VOICE_STOPPED
VOICE_STATE
ERROR
TASK_COMPLETED
```

---

# 7. Request Data Model

A request should carry:

```text
request_id
session_id
input_type
text
language
active_task_id
timestamp
metadata
```

Pydantic schemas shall validate all external request payloads.

---

# 8. Orchestrator Requirements

The orchestrator shall:

1. Create request context.
2. Load active task.
3. Retrieve relevant context.
4. Retrieve relevant memory.
5. Ask AI/reasoning layer for structured interpretation.
6. Validate structured decision.
7. Route to answer/tool/task path.
8. Run permission checks.
9. Execute tools.
10. Observe results.
11. Verify results.
12. Update task.
13. Persist relevant state.
14. Generate final response.
15. Stream events where applicable.

The orchestrator must not contain individual low-level OS/browser/Gmail implementations.

---

# 9. Intelligence Layer

## 9.1 Intent Analyzer

Converts natural-language input to a structured intent.

Example:

```json
{
  "intent": "MULTI_STEP_TASK",
  "entities": {
    "application": "Chrome",
    "website": "YouTube",
    "query": "Arijit Singh"
  }
}
```

## 9.2 Reasoning Engine

Produces:

```text
goal
context_required
memory_required
decision
tools_required
plan_required
risk
confirmation
verification_strategy
failure_strategy
```

The reasoning engine must not output arbitrary executable code.

## 9.3 Decision Engine

Valid decision values:

```text
DIRECT_ANSWER
MEMORY_LOOKUP
WEB_SEARCH
SYSTEM_TOOL
BROWSER_TOOL
GMAIL_TOOL
MULTI_STEP_TASK
ASK_CLARIFICATION
REFUSE_UNSAFE_ACTION
```

---

# 10. AI Provider Architecture

Use an interface:

```text
AIProvider
├── generate()
├── stream()
├── health_check()
└── get_model_info()
```

Possible implementations:

```text
SelfHostedOpenAICompatibleAdapter
RemoteAPIAdapter
FutureProvider
```

The primary deployment shall support:

```text
MJ
→ Tailscale
→ Self-hosted AI API
```

Required configuration:

```text
AI_BASE_URL
AI_API_KEY
AI_MODEL
AI_TIMEOUT
AI_MAX_RETRIES
```

The API key is server-side only.

---

# 11. Memory Architecture

## Initial

SQLite + SQLAlchemy.

Entities:

```text
sessions
conversations
messages
tasks
task_steps
memories
memory_links
tool_executions
confirmations
settings
integrations
audit_events
```

## Memory Layers

```text
Short-term
→ current session/task context

Long-term
→ user-approved persistent information
```

## Future

Use sqlite-vec first when semantic retrieval is required. Qdrant or PostgreSQL/pgvector can be considered only if the system evolves beyond the local-first architecture.

---

# 12. Security Architecture

## Boundaries

```text
Frontend
 ↓
FastAPI
 ↓
Orchestrator
 ↓
Security / Permission Engine
 ↓
Tool Registry
 ↓
External/System Adapter
```

## Secrets

Secrets must not exist in:

- React bundles.
- UI state.
- Git.
- Logs.
- AI prompts.
- Task history.

Use environment variables during development and OS secure storage where practical.

---

# 13. Permission Engine

Tool metadata must include:

```text
permission_level
confirmation_required
```

Example:

```text
system.read_processes       LOW
system.open_application     LOW
system.create_folder        MEDIUM
system.close_application    MEDIUM
system.delete_file          HIGH
gmail.send                  HIGH
system.kill_process        HIGH
```

High-risk actions pause in:

```text
AWAITING_CONFIRMATION
```

until an approved confirmation event is received.

---

# 14. Tool Registry

Every tool must declare:

```text
name
description
input_schema
permission_level
confirmation_required
timeout
execute()
verify()
error_mapping()
```

Tool execution must be isolated from reasoning.

---

# 15. System Adapter

Windows implementation:

- PyAutoGUI where appropriate.
- pywin32.
- psutil.
- Windows-native APIs.
- subprocess only when controlled and validated.

Capabilities:

```text
applications
filesystem
audio
display
processes
windows
```

The system adapter should expose controlled operations, not an unrestricted command shell.

---

# 16. Browser Adapter

Use Playwright.

Components:

```text
BrowserSessionManager
BrowserTool
BrowserObservation
BrowserVerification
```

Responsibilities:

- Browser lifecycle.
- Context.
- Pages.
- Tabs.
- Navigation.
- DOM/page observation.
- Click/type/scroll.
- Verification.

Do not attempt to bypass:

- CAPTCHA.
- Authentication.
- Access controls.
- Website security controls.

---

# 17. Web Search Adapter

```text
WebSearchProvider
├── Search API implementation
├── Browser retrieval implementation
└── Future providers
```

The orchestrator should depend on the interface, not a provider.

---

# 18. Gmail Adapter

Use Gmail API + OAuth 2.0.

Components:

```text
GmailAuth
GmailService
GmailSearch
GmailFilter
GmailDraft
GmailSend
GmailVerification
```

Browser automation should not replace Gmail API capabilities.

---

# 19. Voice Architecture

Use provider adapters.

Primary:

```text
Real-time voice provider
```

Fallback:

```text
faster-whisper → STT
Piper          → TTS
```

Voice layer:

```text
VoiceInterface
├── PrimaryProvider
├── LocalFallback
├── VAD
├── AudioInput
├── AudioOutput
└── InterruptionManager
```

The voice provider may interpret speech but must not directly execute MJ tools.

---

# 20. Task State Machine

Required states:

```text
CREATED
PLANNING
AWAITING_CONFIRMATION
RUNNING
PAUSED
INTERRUPTED
WAITING_USER
VERIFYING
COMPLETED
FAILED
CANCELLED
```

Persistent task fields:

```text
task_id
request
status
priority
current_step
steps
context
interruption_state
confirmation_state
retry_count
result
error
created_at
updated_at
```

---

# 21. Verification Architecture

Every tool should expose a verification strategy.

Examples:

```text
File tool
→ filesystem verification

Application tool
→ process/window verification

Browser tool
→ URL/DOM/state verification

Gmail tool
→ API verification
```

A tool result should contain:

```text
success
status
data
verification_status
error
retryable
```

---

# 22. Error Architecture

Standard error object:

```text
error_code
message
retryable
user_action_required
source
correlation_id
```

Core codes:

```text
AI_TIMEOUT
AI_AUTH_FAILED
AI_UNAVAILABLE
TAILSCALE_UNAVAILABLE
PERMISSION_DENIED
APP_NOT_FOUND
TOOL_NOT_FOUND
BROWSER_TIMEOUT
GMAIL_AUTH_FAILED
CONFIRMATION_TIMEOUT
VERIFICATION_FAILED
AMBIGUOUS_REQUEST
```

---

# 23. Frontend State Architecture

Global state:

```text
chatStore
taskStore
voiceStore
settingsStore
connectionStore
memoryStore
```

The frontend should render backend state received from API/WebSocket events.

---

# 24. Real-Time Event Flow

Example:

```text
USER_INPUT
 ↓
TASK_CREATED
 ↓
THINKING
 ↓
PLANNING
 ↓
TOOL_STARTED
 ↓
TOOL_PROGRESS
 ↓
TOOL_RESULT
 ↓
VERIFYING
 ↓
TASK_UPDATED
 ↓
TEXT_DELTA
 ↓
TASK_COMPLETED
```

For confirmation:

```text
TOOL_REQUEST
 ↓
PERMISSION_CHECK
 ↓
CONFIRMATION_REQUESTED
 ↓
USER APPROVE/REJECT
 ↓
EXECUTE/CANCEL
```

---

# 25. Always-On Architecture

Initial:

```text
Tauri application
+
MJ engine
+
Health monitor
```

Advanced:

```text
Background service
→ Wake word
→ Voice session
→ Orchestrator
```

Always-on microphone must be opt-in/configurable.

---

# 26. Performance Requirements

MJ is a local desktop product; therefore avoid unnecessary infrastructure.

Initial architecture should avoid:

- Kubernetes.
- Redis.
- Multiple microservices.
- Large vector database.
- Heavy always-running processes not required by the active feature set.

Use:

- Async Python.
- SQLite.
- Lazy voice initialization.
- Reusable browser contexts.
- Bounded retries.
- Streaming where useful.

---

# 27. Testing Requirements

Backend:

**pytest**

Frontend:

**Vitest**

E2E:

**Playwright**

API:

**pytest + httpx**

Required coverage:

- AI adapter.
- Intent/decision logic.
- Task state.
- Permissions.
- Tool schemas.
- Memory.
- API.
- WebSocket events.
- UI state.
- Error handling.
- Verification.

Real browser/system integration tests should be separated from unit tests.

---

# 28. CI/CD Requirements

GitHub Actions shall run:

```text
Python lint
→ Python tests
→ TypeScript typecheck
→ Frontend tests
→ Security checks
→ Build
```

Release pipeline:

```text
Validated merge
→ Desktop build
→ Packaging
→ Release artifact
```

---

# 29. Deployment Model

Development:

```text
Tauri UI
+
local FastAPI
+
self-hosted AI over Tailscale
+
local SQLite
```

Production desktop:

```text
Tauri application
+
Python engine/sidecar
+
local database
+
configured integrations
```

---

# 30. Non-Functional Requirements

## Reliability

- No silent task failures.
- No fake completion.
- Recovery where possible.

## Security

- Least privilege.
- Secret protection.
- Confirmation for high-risk actions.

## Maintainability

- Modular adapters.
- Shared schemas.
- Small tools.
- No vendor lock-in.

## Performance

- Fast UI response.
- Bounded retries.
- Async I/O.
- Low idle resource usage.

## Observability

- Structured logs.
- Correlation IDs.
- Task IDs.
- Error IDs.
- Tool execution records.

---

# 31. Architecture Completion Criteria

SRD implementation is structurally correct when:

1. UI cannot directly execute privileged actions.
2. AI cannot execute arbitrary shell commands.
3. Tools are registered and permission-aware.
4. Task state is explicit and persistent.
5. Memory is separate from conversation UI.
6. Provider adapters isolate external vendors.
7. Verification is part of tool execution.
8. High-risk actions stop for confirmation.
9. API keys never reach frontend.
10. Testing exists at unit/integration/E2E levels.
