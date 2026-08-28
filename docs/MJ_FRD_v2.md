# MJ — Functional Requirements Document (FRD)

## Document Information

| Field | Value |
|---|---|
| Product | MJ — Personal AI Operating Assistant |
| Document | Functional Requirements Document |
| Version | 2.0 |
| Status | Functional Baseline |
| Target | Windows 10/11 |
| Interaction | Voice-first + Keyboard/Text |
| Primary AI | Self-hosted AI API over Tailscale |
| Email | Gmail API + OAuth 2.0 |
| Browser | Playwright |
| Initial Memory | SQLite |
| Testing | Manual + Automated from Phase 0 |

---

# 1. Product Vision

MJ is a personal AI operating assistant rather than a simple chatbot.

MJ shall understand what the user is asking, use conversation context and relevant memory, reason about the appropriate response or action, select a controlled capability, execute it, observe what happened, verify the result, remember useful information, and respond naturally.

The core product loop is:

**Input → Understand → Context/Memory → Think/Reason → Decide → Plan → Permission → Act → Observe → Verify → Remember → Respond**

For multi-step tasks:

**Plan → Act → Observe → Verify → Next Step**

---

# 2. Product Goals

MJ shall:

1. Provide natural personal-assistant interaction.
2. Accept keyboard and voice input.
3. Prioritize voice interaction in later phases.
4. Understand Hindi, Hinglish and English.
5. Reason before performing actions.
6. Remember useful user-approved context.
7. Control authorized Windows functions.
8. Control supported browsers through Playwright.
9. Search the web when current/external information is needed.
10. Read, search, filter, summarize and draft Gmail messages.
11. Send Gmail messages under a confirmation policy.
12. Handle interruptions and task cancellation.
13. Verify actions before reporting success.
14. Use the user's self-hosted AI API through Tailscale.
15. Remain available as a desktop/background assistant.
16. Keep the architecture provider-independent and modular.

---

# 3. Users and Permissions

## 3.1 Primary User

MJ initially targets a single authorized user.

The user can:

- Interact with MJ.
- Configure AI connectivity.
- Configure voice.
- Authorize Gmail.
- Review/manage memory.
- Approve or reject sensitive operations.
- Enable/disable background behavior.
- Review task status and errors.

---

# 4. Functional Scope

## 4.1 Input

MJ shall support:

- Keyboard text.
- Voice input.
- Voice-to-text or real-time audio provider input.
- Mixed text/voice sessions.
- Hindi.
- Hinglish.
- English.

## 4.2 Output

MJ shall support:

- Text response.
- Voice response.
- Streaming response where supported.
- Natural conversational responses.
- Context-aware responses.

---

# 5. FR-001 — Text Conversation

MJ shall provide a text chat interface.

### Requirements

- User can enter a command/message.
- MJ displays the request.
- MJ processes the request through the common orchestration pipeline.
- MJ returns a response or action result.
- Conversation context remains available within the session.
- Errors are shown without exposing secrets.

### Examples

`Notepad kholo`

`Latest NVIDIA news batao`

`Aaj ke important emails batao`

---

# 6. FR-002 — Voice Interaction

MJ shall support voice interaction as a first-class capability.

### Requirements

- Microphone permission must be explicit.
- Voice input must enter the same intent/reasoning pipeline as text.
- Voice mode can be enabled/disabled.
- Speech can be interrupted.
- Voice state is visible in the UI.

### Future/Advanced

- Wake word.
- Continuous listening.
- Low-resource background listening.
- Real-time conversational turn taking.

---

# 7. FR-003 — Natural Language Understanding

MJ shall understand conversational commands rather than requiring rigid syntax.

Examples:

`Volume thoda kam kar do`

`Downloads mein MJ ka folder bana do`

`Usme Arijit Singh search karo`

The system must resolve context where confidence is sufficient and ask for clarification when ambiguity could cause an incorrect action.

---

# 8. FR-004 — Thinking and Reasoning

MJ shall evaluate every request before selecting a response or action.

The reasoning process must determine:

- Intent.
- Relevant context.
- Relevant memory.
- Whether direct AI response is enough.
- Whether web access is needed.
- Whether a tool is required.
- Which tool is appropriate.
- Whether the task is single-step or multi-step.
- Risk level.
- Confirmation requirement.
- Verification method.
- Failure strategy.

The reasoning engine should output structured decisions, not executable source code.

---

# 9. FR-005 — Decision Routing

MJ shall support these decision classes:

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

The preferred decision order is:

```text
Safety
↓
User intent
↓
Context
↓
Available capabilities
↓
Lowest-complexity valid path
↓
Verification
```

---

# 10. FR-006 — Context

MJ shall maintain:

### Session context

- Recent messages.
- Current task.
- Current browser context.
- Pending confirmations.
- Recent tool results.
- Temporary task variables.

### Contextual references

MJ should resolve terms such as:

- `it`
- `this`
- `that`
- `usme`
- `isko`
- `phir`
- `same one`

when the reference is sufficiently clear.

---

# 11. FR-007 — Persistent Memory

MJ shall remember useful information across sessions where the user has permitted persistence.

Potential memory:

- User preferences.
- Project information.
- Frequently used workflows.
- Important facts.
- Preferred applications/websites.

Memory shall be manageable by the user.

Required operations:

```text
remember
retrieve
search
update
forget/delete
```

MJ must not inject the entire memory database into every AI request. Only relevant memories should be retrieved.

---

# 12. FR-008 — System Application Control

MJ shall support controlled application operations.

### Required

- Open application.
- Find application.
- Close application.
- Open File Explorer/My Computer.
- Open common Windows applications.
- Switch/select supported windows.

### Example

`Notepad kholo`

Expected:

```text
Intent
→ Tool selection
→ Permission
→ Execute
→ Verify
→ Response
```

---

# 13. FR-009 — File and Folder Operations

Initial capabilities:

- Create folder.
- Open folder.
- Search files/folders.
- Resolve known locations.

Future capabilities:

- Rename.
- Copy.
- Move.
- Delete with confirmation.
- Batch operations.

### Example

`Downloads mein AIQA folder bana do`

The folder must be verified after creation.

---

# 14. FR-010 — Windows System Controls

MJ shall support authorized controls including:

- Volume increase/decrease.
- Volume set.
- Mute/unmute where supported.
- Brightness increase/decrease.
- Brightness set where supported.
- Process inspection.
- Task Manager/process information.
- Window control.

Each operation shall be represented as a controlled tool.

---

# 15. FR-011 — Process Monitoring

MJ shall provide supported process information.

Example:

`Task Manager check karke batao kya heavy chal raha hai`

Expected:

1. Collect available process metrics.
2. Rank relevant processes.
3. Explain CPU/RAM usage.
4. Clearly state limitations if some information is unavailable.

---

# 16. FR-012 — Browser Control

MJ shall control supported browsers using Playwright.

### Capabilities

- Open browser.
- Navigate.
- Search.
- Type.
- Click.
- Scroll.
- Back/forward.
- Manage supported tabs.
- Read relevant page information.
- Perform multi-step browser workflows.

---

# 17. FR-013 — YouTube / Media Workflow

MJ shall support browser workflows such as:

```text
YouTube kholo
→ Search artist/song
→ Inspect results
→ Select relevant result
→ Play
→ Verify
```

Additional conversational commands may use existing browser context:

`Scroll karo`

`Volume kam karo`

`Next song chalao`

Where browser page state is ambiguous, MJ should ask rather than guess.

---

# 18. FR-014 — Web Search Fallback

MJ shall use web search when:

- User explicitly requests search.
- Current information is required.
- Existing AI knowledge may be insufficient/outdated.
- External verification is needed.

Flow:

```text
User request
→ Reasoning
→ Current/external information required?
→ Web search
→ Process results
→ AI synthesis
→ Answer
```

---

# 19. FR-015 — Gmail Integration

MJ shall support an authorized Gmail account through Gmail API + OAuth 2.0.

### Required

- Connect account.
- Read emails.
- Search emails.
- Filter emails.
- Summarize emails.
- Identify unread/important mail.
- Draft emails.
- Draft replies.
- Send email with confirmation.
- Archive/label/delete according to policy.

Browser automation should not be used for Gmail operations when the Gmail API supports the requirement.

---

# 20. FR-016 — Gmail Search and Filtering

Supported filters:

- Sender.
- Subject.
- Keyword.
- Date.
- Unread.
- Important.
- Attachment.
- Project/topic.

Examples:

`Aaj ke unread important emails batao`

`AIQA ke pichle 7 din ke emails dikhao`

---

# 21. FR-017 — Gmail Draft and Send

The user can request:

`Rahul ko meeting ka email draft karo`

MJ shall:

1. Identify recipient.
2. Generate subject.
3. Generate body.
4. Show draft as required.
5. Apply risk policy.
6. Ask for confirmation where required.
7. Send.
8. Verify API result.
9. Report actual status.

MJ must not claim that an email was sent unless the service confirms it.

---

# 22. FR-018 — Permission and Confirmation

### LOW

Examples:

- Read system information.
- Web search.
- Open an application.

### MEDIUM

Examples:

- Create folder.
- Close application.
- Browser navigation.
- Move files.

### HIGH

Examples:

- Delete files.
- Kill processes.
- Send email.
- Change credentials.
- Irreversible external communication.

High-risk operations require explicit confirmation by default.

---

# 23. FR-019 — Task Planning

MJ shall decompose complex requests into steps.

Example:

```text
Chrome kholo, YouTube par Arijit Singh search karo aur
pehla relevant song chalao.
```

Plan:

```text
1. Open Chrome
2. Verify
3. Open YouTube
4. Verify
5. Search
6. Verify
7. Inspect results
8. Select result
9. Play
10. Verify
```

---

# 24. FR-020 — Task State

Tasks shall support:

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

Task state must be persisted sufficiently to support interruption and recovery.

---

# 25. FR-021 — Interruption / Barge-In

If MJ is speaking and the user starts a new command:

```text
MJ speaking
→ detect user speech
→ INTERRUPT
→ stop/cancel TTS
→ preserve task state
→ capture new command
→ process new command
→ decide resume/pause/cancel old task
```

The current task must not silently disappear.

---

# 26. FR-022 — Voice Session

Voice session shall include:

- Microphone state.
- Listening state.
- Processing state.
- Speaking state.
- Error state.
- Provider state.
- Interruption state.

---

# 27. FR-023 — Primary and Fallback Voice

The preferred architecture uses a real-time voice provider such as Gemini Live as the primary online experience.

Local fallback:

- faster-whisper for STT.
- Piper for TTS.

The provider is an adapter and cannot directly execute MJ tools.

---

# 28. FR-024 — Always-Available Desktop Assistant

MJ shall support a background/resident architecture.

Capabilities:

- Start with system.
- Run in background.
- Health monitoring.
- Optional voice listener.
- User-controlled enable/disable.

Always-on voice and wake-word features are advanced phases and should not be required for the first core text MVP.

---

# 29. FR-025 — Self-Hosted AI API

MJ shall connect to the user's self-hosted AI endpoint.

Required configuration:

```text
AI_BASE_URL
AI_API_KEY
AI_MODEL
AI_TIMEOUT
AI_MAX_RETRIES
```

Network:

```text
MJ
→ Tailscale
→ Self-hosted AI API
→ Model
→ Response
```

---

# 30. FR-026 — AI Provider Abstraction

MJ shall use a provider interface.

Required conceptual operations:

```text
generate()
stream()
health_check()
get_model_info()
```

Provider changes must not require rewriting the MJ orchestrator.

---

# 31. FR-027 — Action Verification

MJ shall verify actions.

Examples:

```text
Folder → filesystem
App → process/window
Browser → URL/DOM
Gmail → API result
```

No unverified success messages.

---

# 32. FR-028 — Error Handling

MJ shall handle:

- AI timeout.
- AI authentication failure.
- Tailscale unavailable.
- Service unavailable.
- Permission denied.
- Application not found.
- Browser timeout.
- Gmail authorization failure.
- Ambiguous request.
- Verification failure.
- Confirmation timeout.

Each error should have:

```text
code
message
retryable
user_action_required
source
correlation_id
```

---

# 33. FR-029 — Natural Interaction

MJ shall:

- Adapt to user's language.
- Support Hindi/Hinglish/English.
- Respond naturally.
- Avoid unnecessary robotic phrasing.
- Use context appropriately.
- Be concise for simple tasks.
- Be detailed when requested.

Mood/tone adaptation means context-aware conversational behavior, not claims of human consciousness or emotions.

---

# 34. FR-030 — Security and Privacy

MJ shall:

- Keep AI API keys out of frontend bundles.
- Keep Gmail OAuth secrets out of frontend state.
- Avoid logging secrets.
- Use explicit permissions.
- Provide memory deletion.
- Restrict tools through the tool registry.
- Avoid arbitrary AI-generated shell execution.

---

# 35. FR-031 — User Experience States

The UI shall support:

```text
IDLE
LISTENING
THINKING
PLANNING
EXECUTING
WAITING_CONFIRMATION
PAUSED
INTERRUPTED
COMPLETED
FAILED
OFFLINE
```

---

# 36. Acceptance Criteria — Core MVP

The core MVP is functionally successful when:

1. Text input reaches FastAPI.
2. FastAPI reaches the self-hosted AI through Tailscale.
3. API key is not exposed.
4. AI response returns correctly.
5. Conversation context works.
6. Structured reasoning can route requests.
7. Basic task state works.
8. Tool calls are validated.
9. Permission checks work.
10. Manual testing is performed from Phase 0.
11. Errors are visible and actionable.
12. No fake success messages are produced.

---

# 37. Feature Priority

## P0

- Text chat.
- Self-hosted AI.
- Tailscale.
- API key security.
- FastAPI.
- Basic UI.
- Basic context.
- Health/error handling.

## P1

- Reasoning.
- Memory.
- Task engine.
- Tool registry.
- Permission system.

## P2

- Windows automation.
- File/folder tools.
- Process monitoring.

## P3

- Web search.
- Browser automation.

## P4

- Gmail.

## P5

- Voice-first.
- Barge-in.
- Wake word.
- Always-on.

## P6

- Advanced semantic memory.
- Advanced planning.
- Proactive assistance.
- Final UI/UX polish.
- Resilience and recovery.

---

# 38. Functional Golden Rule

Every MJ capability follows:

**Understand → Reason → Decide → Permission → Execute → Observe → Verify → Remember → Respond**
