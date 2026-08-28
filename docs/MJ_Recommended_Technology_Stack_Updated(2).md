# MJ --- Recommended Technology Stack

**Product:** MJ --- Personal AI Operating Assistant\
**Based on:** MJ Functional Requirements Document v1.0\
**Status:** Recommended Technical Baseline\
**Purpose:** Define the technologies, frameworks, libraries,
infrastructure, and architectural choices recommended for implementing
MJ.

------------------------------------------------------------------------

## 1. Executive Recommendation

### Recommended Primary Stack

  -----------------------------------------------------------------------
  Layer                   Recommended Technology  Purpose
  ----------------------- ----------------------- -----------------------
  Desktop application     Tauri 2                 Lightweight desktop
                                                  shell

  Frontend                React + TypeScript      Chat UI, task state,
                                                  settings, permissions

  Local backend           Python                  AI orchestration,
                                                  tools, memory, task
                                                  execution

  Local API               FastAPI                 Communication between
                                                  UI and MJ engine

  AI integration          OpenAI-compatible HTTP  Self-hosted AI API
                          client                  integration

  Browser automation      Playwright              Browser navigation and
                                                  interaction

  Desktop automation      PyAutoGUI + OS-specific Mouse/keyboard and
                          APIs                    application control

  Windows APIs            pywin32                 Windows-specific system
                                                  control

  Linux APIs              subprocess / DBus /     Linux system control
                          xdotool-compatible      
                          tooling                 

  Memory database         SQLite initially        Local persistent state

  Vector memory           sqlite-vec or Qdrant    Semantic memory
                          later                   retrieval

  Structured ORM          SQLAlchemy              Database abstraction

  Gmail                   Google Gmail API +      Authorized email access
                          OAuth 2.0               

  Web retrieval           Dedicated search API /  Current information
                          approved browser        
                          retrieval               

  Voice STT               Whisper /               Speech-to-text
                          faster-whisper          

  Voice TTS               Piper or configurable   Text-to-speech
                          TTS API                 

  Wake word               openWakeWord            Future wake-word
                                                  support

  Task/event model        Python async +          Multi-step execution
                          persistent task state   

  Validation              Pydantic                Typed data and tool
                                                  schemas

  Logging                 Python logging +        Diagnostics
                          structured JSON logs    

  Backend testing         pytest                  Unit/integration
                                                  testing

  Frontend testing        Vitest + Playwright     UI and E2E testing

  Packaging               Tauri bundling + Python Desktop distribution
                          sidecar/package         

  Private network         Tailscale               Secure access to
                                                  self-hosted AI

  CI/CD                   GitHub Actions          Build and test
                                                  automation
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 2. Architecture

The architecture should be split into independent layers rather than
placing AI, automation, memory, and system control directly inside the
UI.

``` text
                    ┌──────────────────────┐
                    │       MJ UI          │
                    │ React + TypeScript   │
                    └──────────┬───────────┘
                               │
                         Local HTTP/WS
                               │
                    ┌──────────▼───────────┐
                    │     FastAPI API      │
                    │ Authentication       │
                    │ Session management   │
                    │ Event streaming      │
                    └──────────┬───────────┘
                               │
                    ┌──────────▼───────────┐
                    │    MJ Orchestrator   │
                    │ Intent / Planning    │
                    │ Context management   │
                    │ Tool selection       │
                    │ Task state           │
                    └─────┬────┬────┬──────┘
                          │    │    │
             ┌────────────┘    │    └─────────────┐
             │                 │                  │
       ┌─────▼─────┐    ┌──────▼─────┐     ┌─────▼─────┐
       │ AI Adapter│    │ Tool Layer │     │   Memory  │
       └─────┬─────┘    └──────┬─────┘     └───────────┘
             │                 │
       ┌─────▼─────┐     ┌─────┼───────────────┐
       │Self-hosted│     │     │       │       │
       │ AI API    │     │System│ Browser│ Gmail│
       └───────────┘     │Tools │ Playwright│ API│
                         └──────┴────────┴───────┘
```

The end-to-end model is:

``` text
User Input
   ↓
Context / Memory
   ↓
AI / Planner
   ↓
Tool Selection
   ↓
Tool Action
   ↓
Observation / Result
   ↓
Task State Update
   ↓
Response
```

------------------------------------------------------------------------

## 3. Desktop Application

### Recommendation: Tauri 2

Tauri is recommended because MJ is expected to behave like a resident
desktop assistant where CPU, memory, and microphone usage matter.

### Advantages

-   Lightweight desktop applications
-   React/TypeScript frontend support
-   Native desktop integration
-   Lower resource footprint than Electron
-   Windows/Linux/macOS support
-   Good fit for background applications

### Alternative: Electron

Electron remains a valid alternative when:

-   Maximum Node.js ecosystem compatibility is required
-   Faster initial development is preferred
-   Higher memory consumption is acceptable

### Recommendation

**Tauri 2 \> Electron** for MJ.

------------------------------------------------------------------------

## 4. Frontend

### React + TypeScript

Recommended packages:

-   React
-   TypeScript
-   Vite
-   TanStack Query
-   Zustand
-   Tailwind CSS
-   React Hook Form
-   Zod

### Frontend Responsibilities

The frontend should handle:

-   Chat interface
-   Conversation history
-   Voice state
-   Task progress
-   Confirmation dialogs
-   Tool/action status
-   Memory management
-   Settings
-   AI endpoint configuration
-   Permission state
-   Error states
-   Browser/task context

### Frontend Must Not Contain

The frontend must not contain:

-   AI API secrets
-   Gmail OAuth secrets
-   System-control logic
-   Browser automation logic
-   Memory retrieval logic

API secrets and sensitive credentials must never be exposed through
client-side code, logs, or UI state.

------------------------------------------------------------------------

## 5. MJ Core / Backend

### Recommendation: Python

Python is the recommended initial engine because MJ depends heavily on:

-   AI APIs
-   Browser automation
-   Speech processing
-   OS automation
-   NLP
-   Machine-learning libraries
-   Rapid experimentation

### Recommended Structure

``` text
mj/
├── core/
│   ├── orchestrator/
│   ├── planner/
│   ├── context/
│   ├── task_manager/
│   └── policies/
│
├── ai/
│   ├── adapters/
│   ├── prompts/
│   └── response_validation/
│
├── tools/
│   ├── system/
│   ├── browser/
│   ├── gmail/
│   ├── web/
│   └── filesystem/
│
├── memory/
│   ├── short_term/
│   ├── long_term/
│   └── retrieval/
│
├── voice/
│   ├── stt/
│   ├── tts/
│   └── wakeword/
│
├── security/
│   ├── permissions/
│   ├── confirmations/
│   └── secrets/
│
├── api/
│   └── routes/
│
└── tests/
```

------------------------------------------------------------------------

## 6. Local API

### FastAPI

FastAPI should be the boundary between the desktop UI and MJ's internal
engine.

``` text
React / Tauri
      │
      │ HTTP / WebSocket
      ▼
   FastAPI
      │
      ▼
   MJ Core
```

### HTTP

Use HTTP for:

-   Commands
-   Settings
-   Memory operations
-   Authentication state
-   Task creation
-   Configuration

### WebSocket

Use WebSocket for:

-   Streaming AI responses
-   Task progress
-   Voice state
-   Tool execution events
-   Real-time interruption
-   Background status

------------------------------------------------------------------------

## 7. AI Provider Architecture

The AI provider must not be hard-coded.

Use an adapter architecture:

``` text
MJ
 │
 ▼
AIProvider Interface
 │
 ├── OpenAI-Compatible Adapter
 ├── Local Model Adapter
 ├── Remote API Adapter
 └── Future Provider
```

Recommended interface:

``` text
generate()
stream()
health_check()
get_model_info()
```

MJ should depend only on the provider interface.

This allows the AI model/provider to change without rewriting the MJ
engine.

Example:

``` text
Model A → Model B
```

should require only configuration or a new adapter, not an architectural
rewrite.

------------------------------------------------------------------------

## 8. Browser Automation

### Recommendation: Playwright

Playwright should be the primary browser-control engine.

Required capabilities include:

-   Navigate
-   Search
-   Type
-   Click
-   Scroll
-   Inspect page state
-   Wait for elements
-   Capture results
-   Maintain browser context

### Architecture

``` text
MJ Planner
    │
    ▼
Browser Tool
    │
    ▼
Playwright
    │
    ▼
Chromium / Chrome / Edge
```

Do not build a custom browser automation engine initially.

MJ must not attempt to bypass:

-   CAPTCHAs
-   Authentication
-   Access controls
-   Website security mechanisms

------------------------------------------------------------------------

## 9. Desktop / System Automation

System automation should be implemented as an adapter layer rather than
scattered automation calls.

``` text
SystemTool
    │
    ├── WindowsAdapter
    ├── LinuxAdapter
    └── macOSAdapter
```

### Cross-platform

-   `subprocess`
-   `pathlib`
-   `psutil`
-   PyAutoGUI

### Windows

-   `pywin32`
-   Windows APIs
-   PowerShell where appropriate

### Linux

-   DBus
-   subprocess
-   OS-native commands
-   Desktop-environment APIs

### Capabilities

The system tool layer should support:

-   Opening applications
-   Opening locations
-   Creating folders
-   Searching files
-   Closing applications
-   Volume control
-   Brightness control where supported
-   Process inspection
-   Task Manager / process-monitoring functionality

Each capability should be an individual controlled tool.

------------------------------------------------------------------------

## 10. Tool Architecture

MJ should use a controlled tool registry.

### Tool Registry

``` text
├── open_application
├── close_application
├── create_folder
├── search_files
├── open_file
├── process_list
├── browser_navigate
├── browser_click
├── browser_type
├── browser_scroll
├── gmail_search
├── gmail_read
├── gmail_create_draft
└── web_search
```

Each tool should define:

``` text
name
description
input_schema
permission_level
confirmation_required
execute()
result_schema
```

### Example

``` text
delete_file

Permission:
HIGH

Confirmation:
REQUIRED

Input:
{
    path: string
}

Output:
{
    success: boolean,
    error?: string
}
```

The AI must not receive unrestricted arbitrary Python or shell execution
capabilities.

------------------------------------------------------------------------

## 11. Task Planning

### Recommendation: Lightweight Custom Task Engine

Do not make LangChain or LangGraph a foundational dependency unless a
concrete requirement appears.

MJ's initial task engine can be simple and explicit.

### Task Model

``` text
Task
 ├── ID
 ├── User request
 ├── Status
 ├── Current step
 ├── Steps[]
 ├── Context
 ├── Tool results
 ├── Created time
 └── Resume state
```

### Example

``` text
Task
│
├── Step 1: Open browser
│      └── SUCCESS
│
├── Step 2: Navigate to website
│      └── SUCCESS
│
├── Step 3: Search
│      └── SUCCESS
│
└── Step 4: Extract result
       └── RUNNING
```

The engine should support:

-   Ordered multi-step plans
-   Sequential execution
-   Observation of results
-   Failure reporting
-   User interruption
-   State persistence
-   Recovery where technically possible

------------------------------------------------------------------------

## 12. Memory

### Phase 1: SQLite

Start with SQLite.

Store:

-   Conversations
-   Messages
-   Tasks
-   Task steps
-   Memories
-   User preferences
-   Tool results
-   Settings
-   Audit events

### Why SQLite?

-   Local
-   Fast
-   Zero infrastructure
-   Easy backups
-   Suitable for a single-user desktop application
-   Simple deployment

### Phase 2: Semantic Memory

Add vector retrieval when required.

#### Option A --- sqlite-vec

Best when keeping the entire application local.

#### Option B --- Qdrant

Better when semantic memory becomes more sophisticated or moves to a
server.

#### Option C --- PostgreSQL + pgvector

Best if MJ eventually becomes a multi-device or cloud-backed system.

### Recommendation

``` text
MVP:
SQLite

Later:
SQLite + sqlite-vec

Large-scale/server version:
PostgreSQL + pgvector
```

Memory must distinguish between short-term context and persistent memory
and retrieve only relevant memories rather than injecting the entire
conversation history into every AI request.

------------------------------------------------------------------------

## 13. Gmail

### Recommendation

Use:

-   Google Gmail API
-   OAuth 2.0

Do not automate Gmail through browser clicks when the Gmail API can
perform the required operation.

Use browser automation only when the required capability is unavailable
through the API.

### Architecture

``` text
MJ
 │
 ▼
Gmail Tool
 │
 ▼
Gmail API
 │
 ▼
Google Account
```

### Required Functionality

-   Read emails
-   Search
-   Filter
-   Summarize
-   Detect unread/important mail
-   Create drafts
-   Draft replies
-   Archive
-   Label
-   Delete according to permissions

Sending email should require explicit confirmation unless a trusted
automation rule has been deliberately configured.

------------------------------------------------------------------------

## 14. Voice

Voice should be implemented through provider adapters.

``` text
Voice Interface

STT
 │
 ├── faster-whisper
 ├── Cloud STT
 └── Future provider

TTS
 │
 ├── Piper
 ├── Cloud TTS
 └── Future provider
```

### Speech-to-Text

Recommended:

**faster-whisper**

Advantages:

-   Local processing
-   Strong accuracy
-   Multiple language support
-   Suitable for English/Hindi/Hinglish depending on model/configuration

### Text-to-Speech

Recommended initial option:

**Piper**

Use an adapter so the TTS provider can be replaced later.

------------------------------------------------------------------------

## 15. Wake Word

### Future Technology: openWakeWord

Possible architecture:

``` text
Microphone
    │
    ▼
Wake-word detector
    │
    ▼
Speech recognition
    │
    ▼
MJ
```

Continuous microphone processing should not be implemented in the first
MVP.

Wake word and advanced always-on behavior belong to the later P5 phase.

------------------------------------------------------------------------

## 16. Interruption / Barge-In

Interruption must be designed into the architecture from the beginning.

### Recommended Flow

``` text
MJ Speaking
     │
     ▼
User starts speaking
     │
     ▼
Cancel TTS
     │
     ▼
Capture new input
     │
     ▼
Create interruption event
     │
     ▼
Update task state
     │
     ▼
Process new instruction
```

Use:

-   Async Python
-   Cancellation tokens/tasks
-   WebSockets
-   Streaming STT/TTS
-   Persistent task state

The system should preserve unfinished task state where technically
possible.

------------------------------------------------------------------------

## 17. Web Search

MJ should have a dedicated web-retrieval adapter.

``` text
WebSearchProvider
│
├── Search API
├── Browser retrieval
└── Future providers
```

### Decision Flow

``` text
Can I answer from existing knowledge?
        │
        ├── YES → Answer
        │
        └── NO
             │
             ▼
       Web retrieval
             │
             ▼
          Analyze
             │
             ▼
           Answer
```

The web layer should be replaceable so the search provider can change
without modifying the orchestrator.

------------------------------------------------------------------------

## 18. Security

Security is a core subsystem, not a later feature.

### Secrets

Use:

-   OS credential store / keychain
-   Environment variables for development
-   Encrypted local storage where appropriate

Never store secrets in:

-   React code
-   Git
-   Logs
-   Task history
-   AI prompts
-   UI state

### Permission Levels

``` text
LOW
 ├── Read files
 ├── Search files
 └── Read system information

MEDIUM
 ├── Open applications
 ├── Create folders
 └── Browser navigation

HIGH
 ├── Delete files
 ├── Kill processes
 ├── Send email
 ├── Change credentials
 └── External communication
```

High-risk operations require explicit confirmation.

------------------------------------------------------------------------

## 19. Tailscale / Network

Use Tailscale for secure access to the self-hosted AI endpoint.

### Architecture

``` text
MJ Desktop
     │
     │ Tailscale
     ▼
Private Network
     │
     ▼
Self-hosted AI API
     │
     ▼
AI Model
```

### Configurable Endpoint

``` text
AI_BASE_URL
AI_API_KEY
AI_MODEL
REQUEST_TIMEOUT
MAX_RETRIES
```

MJ should perform:

-   Health checks
-   Timeout handling
-   Bounded retries
-   Authentication failure handling
-   Service unavailable handling

------------------------------------------------------------------------

## 20. Configuration

Use a typed configuration system.

### Recommendation: Pydantic Settings

``` text
config
├── AI
│   ├── endpoint
│   ├── model
│   ├── timeout
│   └── retry_count
│
├── Voice
│   ├── STT provider
│   ├── TTS provider
│   └── wake word enabled
│
├── Browser
│   ├── browser
│   └── profile
│
├── Security
│   ├── confirmation policy
│   └── trusted tools
│
└── Memory
    ├── database
    └── retrieval settings
```

------------------------------------------------------------------------

## 21. Observability

Use structured logging.

Recommended:

-   Python `logging`
-   JSON logging
-   Rotating file logs
-   Error IDs
-   Task IDs
-   Correlation IDs

Example:

``` text
[task:8f21]
[tool:browser_search]
[status:failed]
[reason:timeout]
```

Never log:

-   API keys
-   OAuth tokens
-   Passwords
-   Private credentials

------------------------------------------------------------------------

## 22. Testing Stack

Because MJ executes real actions, testing must be stronger than ordinary
chatbot testing.

### Backend

Use:

**pytest**

Test:

-   AI adapters
-   Memory
-   Tool validation
-   Permission policies
-   Task state
-   Error handling
-   Retry logic

### API

Use:

**pytest + httpx**

Test:

-   REST endpoints
-   WebSocket events
-   Authentication
-   Invalid requests

### Frontend

Use:

**Vitest**

Test:

-   Components
-   State management
-   UI behavior

### End-to-End

Use:

**Playwright**

Test:

``` text
User command
    ↓
UI
    ↓
FastAPI
    ↓
MJ engine
    ↓
Mock tool
    ↓
Result
    ↓
UI
```

Real browser automation should have a separate integration test suite.

------------------------------------------------------------------------

## 23. CI/CD

Use GitHub Actions.

### Pipeline

``` text
Pull Request
    │
    ├── Python lint
    ├── Python tests
    ├── TypeScript typecheck
    ├── Frontend tests
    ├── Security checks
    └── Build
             │
             ▼
          Merge
             │
             ▼
       Release build
```

### Recommended Tools

-   Ruff
-   Pytest
-   MyPy
-   ESLint
-   Prettier
-   Vitest
-   Playwright
-   npm / pnpm
-   GitHub Actions

------------------------------------------------------------------------

## 24. Dependency Management

### Python

Use:

**uv**

instead of manually managing pip/venv workflows.

Recommended files:

``` text
pyproject.toml
uv.lock
```

### Frontend

Use:

**pnpm**

for the TypeScript/React workspace.

------------------------------------------------------------------------

## 25. Recommended Monorepo

``` text
mj/
│
├── apps/
│   ├── desktop/
│   │   ├── src/
│   │   └── src-tauri/
│   │
│   └── mj-engine/
│       ├── core/
│       ├── ai/
│       ├── tools/
│       ├── memory/
│       ├── voice/
│       ├── security/
│       ├── api/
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
│   ├── FRD.md
│   ├── SRD.md
│   ├── ARCHITECTURE.md
│   ├── SECURITY.md
│   └── TECH-STACK.md
│
├── scripts/
│
├── pyproject.toml
├── pnpm-workspace.yaml
└── README.md
```

------------------------------------------------------------------------

## 26. MVP Technology Selection

The recommended implementation follows the priority sequence **P0 →
P5**, with text/self-hosted AI first and voice, wake-word, and advanced
autonomous behavior later.

### P0

Use only:

-   Tauri 2
-   React
-   TypeScript
-   Vite
-   Python
-   FastAPI
-   Pydantic
-   SQLite
-   Self-hosted AI adapter
-   pytest
-   GitHub Actions

Do not build voice, browser automation, Gmail, or advanced semantic
memory yet.

### P1

Add:

-   Memory layer
-   System tools
-   Permission engine
-   Basic web retrieval
-   psutil
-   OS-specific adapters

### P2

Add:

-   Playwright
-   Browser context
-   Browser tool registry
-   Browser result observation

### P3

Add:

-   Gmail API
-   OAuth
-   Gmail permission scopes
-   Draft/send confirmation flow

### P4

Add:

-   faster-whisper
-   Piper
-   Streaming audio
-   WebSocket events
-   Barge-in/cancellation

### P5

Add:

-   openWakeWord
-   Advanced task planner
-   Persistent task recovery
-   Proactive assistance
-   Always-on optimization

------------------------------------------------------------------------

## 27. Technology Choices to Avoid Initially

### LangChain

Useful for experimentation, but MJ's tool/task architecture is specific
enough that a custom lightweight abstraction will initially be easier to
understand, control, and test.

### LangGraph

Potentially useful for complex stateful agents later, but unnecessary
for P0/P1.

### Kubernetes

Unnecessary for the initial desktop application.

### Redis

No strong reason to introduce Redis while MJ is primarily a single-user
local application.

### PostgreSQL

Useful later, but SQLite is sufficient initially.

### Microservices

Do not split MJ into multiple network services prematurely.

### Custom Browser Automation

Use Playwright.

### Direct Arbitrary Shell Execution by AI

Do not implement this.

------------------------------------------------------------------------

## 28. Final Recommended Stack

``` text
┌─────────────────────────────────────────────┐
│                 MJ Desktop                  │
├─────────────────────────────────────────────┤
│ Tauri 2                                     │
│ React + TypeScript + Vite                   │
│ Zustand + TanStack Query                    │
├─────────────────────────────────────────────┤
│                 Local API                   │
├─────────────────────────────────────────────┤
│ FastAPI + WebSockets                        │
├─────────────────────────────────────────────┤
│                 MJ Engine                   │
├─────────────────────────────────────────────┤
│ Python + Pydantic + asyncio                 │
│ Custom lightweight orchestrator             │
│ Custom tool/permission architecture         │
├─────────────────────────────────────────────┤
│ AI              │ Tools       │ Memory      │
│                 │             │             │
│ AI Adapter      │ Playwright  │ SQLite      │
│ OpenAI-compatible│ System API │ sqlite-vec  │
│ Self-hosted API │ Gmail API   │ Qdrant later│
└─────────────────────────────────────────────┘
```

### Final Baseline

**Desktop:** Tauri 2\
**UI:** React + TypeScript + Vite\
**Backend:** Python + FastAPI\
**Orchestration:** Custom lightweight async task engine\
**AI:** OpenAI-compatible provider adapter\
**Browser:** Playwright\
**System:** PyAutoGUI + psutil + OS adapters\
**Database:** SQLite\
**Semantic memory:** sqlite-vec later\
**Email:** Gmail API + OAuth 2.0\
**Voice:** faster-whisper + Piper\
**Wake word:** openWakeWord later\
**Network:** Tailscale\
**Configuration:** Pydantic Settings\
**Testing:** pytest + Vitest + Playwright\
**Linting/typing:** Ruff + MyPy + ESLint\
**Package management:** uv + pnpm\
**CI/CD:** GitHub Actions

This stack keeps the initial MJ implementation lightweight, local-first,
secure, testable, provider-independent, and extensible toward browser
automation, Gmail, voice, persistent task recovery, and proactive
assistance.


---

# 29. Updated Voice Architecture

## Final Recommendation

MJ should use a hybrid voice architecture with a cloud-based real-time voice provider as the primary experience and local components as fallback.

### Primary Voice Experience

**Gemini Live / Gemini real-time audio capability**

Use the primary real-time voice provider for:

- Live speech input
- Real-time conversational interaction
- Natural spoken responses
- Hindi, English, and Hinglish interaction where supported by the configured provider
- Streaming audio
- Fast conversational turn-taking
- Future interruption/barge-in handling

The voice provider must be integrated through an adapter and must not directly receive unrestricted access to MJ system tools.

## Local Fallback

Keep local providers available as fallback:

### Speech-to-Text

**faster-whisper**

Use when:

- Internet connectivity is unavailable
- The primary voice provider is unavailable
- A local/offline voice mode is required
- Privacy-sensitive workflows require local speech processing

### Text-to-Speech

**Piper**

Use when:

- Offline speech output is required
- The primary voice provider is unavailable
- A lightweight local TTS fallback is needed

Piper is therefore a fallback provider, not the primary premium conversational voice experience.

## Voice Provider Architecture

```text
                    ┌─────────────────────┐
                    │    Voice Interface  │
                    └──────────┬──────────┘
                               │
              ┌────────────────┴────────────────┐
              │                                 │
              ▼                                 ▼
     Primary Real-Time Voice             Local Fallback
              │                                 │
       Gemini Live Adapter              ┌────────┴────────┐
              │                         │                 │
              │                 faster-whisper        Piper
              │                    STT                TTS
              │
              ▼
       Streaming Audio Events
              │
              ▼
        MJ Orchestrator
```

## Core Security Rule

The voice provider is responsible for voice interaction, but the MJ Core remains responsible for execution control.

```text
Microphone
    ↓
Voice Provider / STT
    ↓
User Intent
    ↓
MJ Orchestrator
    ↓
Permission + Policy Check
    ↓
Tool Selection
    ↓
Controlled Tool Execution
    ↓
Result
    ↓
Response Generation
    ↓
Voice Provider / TTS
    ↓
Speaker
```

The voice provider must **not directly execute**:

- Arbitrary shell commands
- File deletion
- Process termination
- Gmail sending
- Browser actions
- System-control operations

All actions must pass through the MJ controlled tool registry, permission system, and confirmation policies.

## Gemini Live Integration Model

The integration should use a dedicated adapter:

```text
ai/
└── adapters/
    ├── provider_interface.py
    ├── self_hosted_adapter.py
    ├── remote_api_adapter.py
    └── gemini_live_adapter.py

voice/
├── interface.py
├── primary/
│   └── gemini_live.py
├── fallback/
│   ├── faster_whisper.py
│   └── piper.py
└── streaming/
    ├── audio_input.py
    ├── audio_output.py
    └── interruption.py
```

The exact implementation should keep the real-time provider isolated so it can be replaced later without rewriting the MJ orchestrator.

## Recommended Voice Modes

### Mode 1 — Primary Online Voice

```text
Mic
 ↓
Gemini Live
 ↓
MJ Orchestrator
 ↓
Memory / Tools / Gmail / Browser / System
 ↓
Gemini Live Audio
 ↓
Speaker
```

Use this as the default voice experience.

### Mode 2 — Local Fallback

```text
Mic
 ↓
faster-whisper
 ↓
MJ Orchestrator
 ↓
Memory / Tools
 ↓
Piper
 ↓
Speaker
```

Use this when the primary real-time voice service is unavailable or when offline mode is selected.

## Provider Health and Fallback Logic

MJ should check the configured primary voice provider before starting a voice session.

```text
Start Voice Session
        ↓
Primary Voice Health Check
        ↓
   Available?
    ├── YES → Gemini Live Voice Mode
    │
    └── NO  → Local Fallback Available?
                   ├── YES → faster-whisper + Piper
                   └── NO  → Show Voice Unavailable State
```

The system should not silently switch providers without informing the user when the fallback materially changes voice quality or privacy characteristics.

## Voice Session Requirements

The voice subsystem should support:

- Streaming input
- Streaming output where supported
- Cancellation
- User interruption
- Session state
- Connection failure handling
- Timeout handling
- Provider health checks
- Fallback selection
- Explicit microphone permission
- Error reporting without exposing secrets

## Interruption / Barge-In

The architecture must support future interruption from the beginning.

```text
MJ Speaking
    ↓
User Starts Speaking
    ↓
Detect New Speech
    ↓
Cancel Current Audio Output
    ↓
Preserve/Update Task State
    ↓
Capture New Instruction
    ↓
Send to MJ Orchestrator
```

For the primary real-time voice mode, interruption should use the provider's supported streaming/session capabilities. For local fallback mode, interruption should be coordinated through Python async cancellation and the local audio pipeline.

## Updated Technology Selection

### P0 — Core Text MVP

Use:

- Tauri 2
- React
- TypeScript
- Vite
- Python
- FastAPI
- Pydantic
- SQLite
- Self-hosted AI adapter
- pytest
- GitHub Actions

Do not require voice for the first core text workflow.

### P1 — Tools and Memory

Add:

- Memory layer
- System tools
- Permission engine
- Basic web retrieval
- psutil
- OS-specific adapters

### P2 — Browser

Add:

- Playwright
- Browser context
- Browser tool registry
- Browser result observation

### P3 — Gmail

Add:

- Gmail API
- OAuth
- Gmail permission scopes
- Draft/send confirmation flow

### P4 — Voice

Add:

**Primary**
- Gemini Live / configured real-time audio provider
- Real-time streaming sessions
- Audio input/output integration

**Fallback**
- faster-whisper
- Piper

**Voice infrastructure**
- Provider adapters
- WebSocket/streaming event integration where required
- Barge-in/cancellation
- Voice session state
- Provider health checks
- Fallback routing

### P5 — Advanced Voice

Add:

- openWakeWord or configurable wake-word provider
- Always-on optimization
- Persistent voice-session recovery where practical
- Proactive assistance
- Advanced interruption behavior

## Updated Final Voice Stack

```text
┌─────────────────────────────────────────────┐
│               MJ Voice Layer                │
├─────────────────────────────────────────────┤
│ PRIMARY                                     │
│ Gemini Live / Real-Time Audio Provider      │
│ • Live speech interaction                   │
│ • Streaming conversation                    │
│ • Natural spoken responses                  │
├─────────────────────────────────────────────┤
│ FALLBACK                                    │
│ faster-whisper → Local STT                  │
│ Piper          → Local TTS                  │
├─────────────────────────────────────────────┤
│ CONTROL                                      │
│ Python asyncio                              │
│ Voice provider adapters                     │
│ Cancellation / interruption                 │
│ Session state                               │
├─────────────────────────────────────────────┤
│ SECURITY                                     │
│ MJ permission engine                        │
│ Controlled tool registry                    │
│ Explicit confirmation for high-risk actions │
└─────────────────────────────────────────────┘
```

## Updated Final Baseline

**Desktop:** Tauri 2  
**UI:** React + TypeScript + Vite  
**Backend:** Python + FastAPI  
**Orchestration:** Custom lightweight async task engine  
**AI:** OpenAI-compatible/self-hosted provider adapter  
**Primary Voice:** Gemini Live or configurable real-time audio provider  
**Local STT Fallback:** faster-whisper  
**Local TTS Fallback:** Piper  
**Voice Architecture:** Provider adapters + streaming + interruption support  
**Browser:** Playwright  
**System:** PyAutoGUI + psutil + pywin32/Windows adapters  
**Database:** SQLite  
**Semantic Memory:** sqlite-vec later  
**Email:** Gmail API + OAuth 2.0  
**Wake Word:** openWakeWord later  
**Network:** Tailscale  
**Configuration:** Pydantic Settings  
**Testing:** pytest + Vitest + Playwright  
**Linting/Typing:** Ruff + MyPy + ESLint  
**Package Management:** uv + pnpm  
**CI/CD:** GitHub Actions  

## Final Architecture Decision

MJ will use a **hybrid voice strategy**:

```text
DEFAULT:
Gemini Live / Real-Time Voice
        ↓
      MJ Core
        ↓
Controlled Tools + Memory
        ↓
Gemini Live Audio

FALLBACK:
faster-whisper
        ↓
      MJ Core
        ↓
      Piper
```

This keeps the primary voice experience natural and real-time while preserving a local/offline fallback. The MJ Core remains provider-independent and retains complete control over permissions, memory, task execution, Gmail access, browser automation, and system actions.
