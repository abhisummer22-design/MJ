# Developer Scripts

Utility scripts for developing and testing MJ locally.

## Available Workflows
- Backend Dev Server: `uv run --package mj-engine uvicorn mj.main:app --reload`
- Backend Tests: `uv run --package mj-engine pytest`
- Frontend Dev Server: `pnpm dev:desktop`
- Typecheck: `pnpm typecheck`
- Check the AI providers (reachable, answering, able to call PC tools; never prints a key):
  `uv run python scripts/check_ai.py` or `uv run python scripts/check_ai.py gemini`
- Check how well the AI model drives the PC tools in text chat, with every tool simulated (nothing on the PC
  is touched): `uv run python scripts/check_tool_calling.py` runs all four checks, about 15 minutes on the local
  model; or one of `single`, `convo --rounds 3`, `slip --samples 6`, `tokens`. Add `--provider gemini` for
  another provider. Run it after any change to the prompt, the tool catalogue or how history reaches the model.
