# MJ — Voice-First AI Operating Assistant

MJ is a local-first, voice-first personal AI operating assistant engineered specifically for Windows 10 and 11. It pairs an extensible desktop interface with a high-performance Python engine capable of orchestrating local tools, secure system automation, persistent memory, and AI reasoning.

---

## Current Status

- **Current Phase:** Phase 0 (Foundation & Bootstrap)
- **Current Step:** Step 0.1 (Fresh Repository Bootstrap)
- **Implementation State:** Clean baseline repository architecture initialized. All advanced capabilities (AI inference, voice processing, system automation, browser automation, Gmail integration, wake word, memory systems) are planned for future phases and **are not implemented yet**.

---

## Technology Stack

| Layer / Component | Technology |
| :--- | :--- |
| **Desktop Shell** | Tauri 2 |
| **Desktop Frontend** | React, TypeScript, Vite |
| **Backend Engine** | Python 3.11+, FastAPI, Uvicorn |
| **Configuration** | Pydantic v2, Pydantic Settings |
| **Database** | SQLite (initial baseline) |
| **Python Packaging** | uv |
| **Frontend Packaging** | pnpm (monorepo workspaces) |
| **Testing** | pytest, pytest-asyncio, httpx |
| **CI / CD** | GitHub Actions |
| **Remote Connectivity** | Tailscale (mesh network for self-hosted AI adapters) |

---

## Repository Structure

```text
MJ/
├── .github/
│   └── workflows/
│       └── ci.yml               # GitHub Actions CI pipeline
├── apps/
│   ├── desktop/                 # Tauri 2 + React + TypeScript desktop client
│   └── mj-engine/               # FastAPI backend engine workspace
├── packages/
│   ├── shared-types/            # Shared TypeScript type definitions
│   └── api-contracts/           # API routes, contracts, and schema definitions
├── infrastructure/
│   ├── tailscale/               # Tailscale secure mesh network configurations
│   └── self-hosted-ai/          # Self-hosted model deployment manifests
├── docs/                        # Architecture and developer documentation
├── scripts/                     # Developer automation scripts
├── .env.example                 # Example environment variables template
├── .gitignore                   # Git ignore rules for node, python, rust, logs
├── README.md                    # Project documentation
├── package.json                 # Root pnpm monorepo workspace manifest
├── pnpm-workspace.yaml          # Monorepo package glob definitions
├── pyproject.toml               # Root uv workspace configuration
└── uv.lock                      # uv locked dependencies
```

### Python Engine Structure (`apps/mj-engine/mj/`)

```text
mj/
├── __init__.py
├── main.py                      # FastAPI application entry point
├── core/
│   ├── __init__.py
│   └── config.py                # Pydantic Settings configuration
├── api/
│   ├── __init__.py
│   └── routes/
│       ├── __init__.py
│       └── health.py            # GET /health endpoint
├── ai/
│   ├── __init__.py
│   └── base.py                  # Base AI provider interface placeholder
├── tools/                       # Tool registry placeholder
├── memory/                      # Memory and context storage placeholder
├── tasks/                       # Task orchestration placeholder
├── security/                    # Permission engine placeholder
├── voice/                       # Voice and audio placeholder
└── tests/                       # Pytest test suite
    ├── __init__.py
    ├── conftest.py
    └── test_health.py
```

---

## Development Commands

### Prerequisites

- Node.js (v20+) & pnpm (v9+)
- Python 3.11+ & uv
- Rust toolchain (for Tauri desktop builds)

### 1. Backend Setup & Run

```bash
# Sync Python workspace dependencies
uv sync --all-packages --dev

# Run unit tests
uv run --package mj-engine pytest

# Start MJ Engine development server
uv run --package mj-engine uvicorn mj.main:app --host 127.0.0.1 --port 8000 --reload
```

Health check verification:
```bash
curl http://127.0.0.1:8000/health
# Response: {"status":"ok","service":"mj-engine"}
```

### 2. Frontend & Desktop Setup & Run

```bash
# Install all workspace dependencies
pnpm install

# Typecheck workspace packages
pnpm typecheck

# Run Vite web frontend dev server
pnpm dev:desktop

# Run Tauri desktop app in dev mode
pnpm tauri dev

# Build desktop web assets
pnpm build:desktop
```

---

## Phase Roadmap Summary

- **Phase 0:** Foundation & Bootstrap (Step 0.1: Repository Bootstrap)
- **Phase 1:** Core Engine, Local Tool Registry & Permission Engine
- **Phase 2:** Local Memory & Context Persistence (SQLite)
- **Phase 3:** Self-Hosted AI Adapters & Tailscale Connectivity
- **Phase 4:** Voice Processing (STT / TTS / Wake Word Pipeline)
- **Phase 5:** System & Browser Automation Integration
- **Phase 6:** End-to-End Orchestration & Desktop UI Polish
