# MJ — Phase 0 / Step 0.5 Report
## Real-Time WebSocket Streaming

**Date:** 2026-08-28  
**Status:** PHASE 0 / STEP 0.5 — PASS  

---

### 1. Implementation Summary

In Phase 0 / Step 0.5, real-time WebSocket streaming was built connecting the React/Tauri desktop UI directly to the self-hosted AI model (`qwen3:14b`) over Tailscale:

1. **WebSocket Endpoint (`apps/mj-engine/mj/api/routes/ws.py`):**
   - Implemented `/ws` endpoint using FastAPI's native async WebSocket infrastructure.
   - Built typed event protocol validating incoming client frames and serializing outgoing server events.
   - Reused `SelfHostedAIAdapter.stream()` without duplicating AI clients or network adapters.
   - Handled stream lifecycle, client disconnects (`WebSocketDisconnect`), and concurrent stream guard (`STREAM_BUSY`).

2. **Frontend WebSocket Service (`apps/desktop/src/services/websocket.ts`):**
   - Implemented `WebSocketClient` class managing connection lifecycle, bounded auto-reconnection, and typed event dispatching.

3. **Zustand Streaming Store Integration (`apps/desktop/src/state/chatStore.ts`):**
   - Added actions: `startStreamingAssistantMessage()`, `appendStreamingDelta()`, and `finishStreaming()`.
   - Updated message model with `isStreaming` flag.

4. **Streaming Hook & UI (`apps/desktop/src/hooks/useWebSocket.ts`, `apps/desktop/src/App.tsx`):**
   - Connected chat message submission to WebSocket `sendStreamingMessage()`.
   - On `RESPONSE_START`: initializes assistant bubble.
   - On `TEXT_DELTA`: incrementally appends token deltas.
   - On `RESPONSE_COMPLETE`: completes generation cleanly.
   - On `ERROR`: preserves partial accumulated output and displays actionable error banner.

---

### 2. WebSocket Contract

**Endpoint Path:** `/ws`

#### Client → Server Messages:
* **`USER_INPUT`**:
  ```json
  {
    "type": "USER_INPUT",
    "request_id": "req-123",
    "session_id": "default-session",
    "input_type": "text",
    "text": "Hello MJ"
  }
  ```
* **`INTERRUPT`**:
  ```json
  {
    "type": "INTERRUPT",
    "request_id": "req-123"
  }
  ```

#### Server → Client Messages:
* **`RESPONSE_START`**:
  ```json
  {
    "type": "RESPONSE_START",
    "request_id": "req-123"
  }
  ```
* **`TEXT_DELTA`**:
  ```json
  {
    "type": "TEXT_DELTA",
    "request_id": "req-123",
    "content": "token_chunk"
  }
  ```
* **`RESPONSE_COMPLETE`**:
  ```json
  {
    "type": "RESPONSE_COMPLETE",
    "request_id": "req-123"
  }
  ```
* **`ERROR`**:
  ```json
  {
    "type": "ERROR",
    "request_id": "req-123",
    "error": {
      "code": "AI_TIMEOUT",
      "message": "AI provider request timed out."
    }
  }
  ```

---

### 3. Streaming Flow

```text
React Desktop UI (ChatArea)
         │  (USER_INPUT event)
         ▼
FastAPI WebSocket (/ws)
         │  (Validate & start)
         ▼
AIProvider.stream() (SelfHostedAIAdapter)
         │  (HTTP / Server-Sent Events)
         ▼
Tailscale Private Mesh Network
         │
         ▼
Self-Hosted AI API (100.64.34.28:11434)
         │  (SSE token stream)
         ▼
FastAPI WebSocket Gateway
         │  (TEXT_DELTA events)
         ▼
React UI (Incremental rendering in real-time)
         │  (RESPONSE_COMPLETE)
         ▼
Stream Finalized
```

---

### 4. Files Created

- `apps/mj-engine/mj/api/routes/ws.py` — WebSocket `/ws` route and typed event handlers.
- `apps/mj-engine/mj/tests/unit/test_ws.py` — Backend WebSocket unit tests.
- `apps/desktop/src/hooks/useWebSocket.ts` — React hook for WebSocket streaming.
- `apps/desktop/src/test/websocket.test.ts` — Frontend WebSocket unit tests.

---

### 5. Files Modified

- `apps/mj-engine/mj/api/routes/__init__.py` — Exported `ws_router`.
- `apps/mj-engine/mj/main.py` — Registered `ws_router`.
- `apps/mj-engine/mj/ai/adapters/self_hosted.py` — Standardized base URL handling.
- `apps/mj-engine/mj/tests/unit/test_config.py` — Updated test defaults.
- `apps/mj-engine/mj/tests/unit/test_ai_adapter.py` — Cleaned config tests.
- `apps/desktop/src/types/api.ts` — Added WebSocket protocol types and `isStreaming`.
- `apps/desktop/src/services/websocket.ts` — Implemented `WebSocketClient` class.
- `apps/desktop/src/state/chatStore.ts` — Added streaming actions (`appendStreamingDelta`, etc.).
- `apps/desktop/src/test/chatStore.test.ts` — Added streaming state tests.
- `apps/desktop/src/App.tsx` — Wired UI to `useWebSocket` hook.

---

### 6. Tests

| Test Suite / Area | Status | Result Details |
| :--- | :--- | :--- |
| **Backend Pytest** | **PASS** | 29/29 tests passed across all unit and integration suites |
| **Frontend Vitest** | **PASS** | 33/33 tests passed across 7 test suites |
| **TypeScript Validation** | **PASS** | `pnpm typecheck` passed with 0 errors |
| **Desktop Web Build** | **PASS** | `tsc && vite build` built clean in 606ms |
| **WebSocket Integration** | **PASS** | Validates `RESPONSE_START` -> `TEXT_DELTA` (15 chunks) -> `RESPONSE_COMPLETE` |
| **Real Streaming Test** | **PASS** | Verified live token streaming from `qwen3:14b` over Tailscale |
| **AI Failure Handling** | **PASS** | Emits typed `ERROR` event without crashing the engine |
| **Network Failure Handling** | **PASS** | Emits `AI_ENDPOINT_UNREACHABLE` on Tailscale drop |
| **Disconnect Cleanup** | **PASS** | Cleans up streaming tasks on WebSocket disconnect |

---

### 7. Regression Verification

- **Phase 0 / Step 0.2 (FastAPI Engine & Baseline):** **PASS**
- **Phase 0 / Step 0.3 (Tauri + React Desktop UI):** **PASS**
- **Phase 0 / Step 0.4 (Real Self-Hosted AI + Tailscale):** **PASS**
- **Phase 0 / Step 0.5 (WebSocket Streaming):** **PASS**

---

### 8. Security Verification

- **AI key in frontend:** **NO**
- **AI key in WebSocket payloads:** **NO**
- **AI key in logs:** **NO**
- **AI key in errors:** **NO**

---

### 9. Remaining Issues

None.

---

### 10. Phase Status

**PHASE 0 / STEP 0.5 — PASS**
