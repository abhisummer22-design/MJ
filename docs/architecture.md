# MJ Architecture Baseline

## High-Level Architecture Overview

MJ is designed as a local-first, voice-first personal AI operating assistant for Windows 10/11.

```
┌─────────────────────────────────────────────────────────┐
│                     Desktop Client                      │
│                 (Tauri 2 + React + TS)                  │
└───────────────────────────┬─────────────────────────────┘
                            │ Local HTTP / WebSocket
┌───────────────────────────▼─────────────────────────────┐
│                       MJ Engine                         │
│                    (Python FastAPI)                     │
├────────────────┬─────────────────┬──────────────────────┤
│ Core & Config  │ Tool Registry   │ Task Orchestration   │
├────────────────┼─────────────────┼──────────────────────┤
│ Security Engine│ Memory & SQLite │ AI Adapter Interface │
└────────────────┴─────────────────┴──────────────────────┘
```

## Guiding Principles
1. **Local-First & Safe:** Privileged system actions are gated by the Security/Permission Engine, never invoked directly from raw UI strings or unconstrained shell commands.
2. **Modular Decoupling:** Tool Registry, Permissions, Memory, and Task Orchestration are kept as separate modules.
3. **Lightweight Baseline:** Minimal initial dependencies, avoiding heavy enterprise frameworks until strictly needed.
