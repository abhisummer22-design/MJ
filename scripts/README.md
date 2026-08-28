# Developer Scripts

Utility scripts for developing and testing MJ locally.

## Available Workflows
- Backend Dev Server: `uv run --package mj-engine uvicorn mj.main:app --reload`
- Backend Tests: `uv run --package mj-engine pytest`
- Frontend Dev Server: `pnpm dev:desktop`
- Typecheck: `pnpm typecheck`
