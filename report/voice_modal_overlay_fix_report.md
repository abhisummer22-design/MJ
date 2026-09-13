# Voice Modal Overlay & Dashboard Background Visibility Report

**Target:** `apps/desktop`  
**Date:** 2026-09-12  
**Status:** VERIFIED & COMPLETE  

---

## 1. Overview & Problem Solved

When clicking "Start Voice Conversation", the Voice modal opened, but the entire MJ Dashboard behind it became completely black and hidden due to an overly opaque backdrop (`rgba(0, 0, 0, 0.75)` with excessive 4px blur).

The user required:
- **Dashboard remains visible in the background** when the Voice modal is active.
- **Dimmed, translucent background**: The Orb, Chat area, and right readouts (State, Work, Memory, Timeline) remain visible behind the modal.
- **Translucent overlay**: Replaced opaque backdrop with `rgba(4, 10, 24, 0.55)` and a subtle `2px` backdrop blur (`backdrop-filter: blur(2px)`).
- **Foreground Voice Card**: Elevated with `position: relative; z-index: 1001;`, deep futuristic background `#0d1627`, cyan border `#1e3a5f`, and soft ambient shadow, ensuring sharp contrast and complete legibility.
- **Accidental Click Prevention & Dismissal**:
  - The modal overlay catches pointer events to protect the background Dashboard from accidental interactions.
  - Clicking the translucent backdrop outside the card gracefully ends/closes the voice modal.
  - Clicking "End Conversation" or the `×` button closes the modal and restores full interactive Dashboard state with zero layout shifts or component re-mounts.

---

## 2. Technical Architecture & Changes

### 2.1 CSS Overlay Styling ([`App.css`](file:///H:/MJ/apps/desktop/src/App.css))
```css
.voice-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(4, 10, 24, 0.55);
  backdrop-filter: blur(2px);
  -webkit-backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  padding: 1.5rem;
}

.voice-card {
  position: relative;
  z-index: 1001;
  background: #0d1627;
  border: 1px solid #1e3a5f;
  border-radius: 12px;
  max-width: 480px;
  width: 100%;
  box-shadow: 0 0 0 1px rgba(56, 189, 248, 0.12), 0 25px 60px -10px rgba(0, 0, 0, 0.85);
  overflow: hidden;
  animation: modal-slide 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.voice-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 1.25rem 1.5rem;
  background: rgba(6, 13, 26, 0.95);
  border-bottom: 1px solid #16324f;
}
```

### 2.2 Modal Interaction & Backdrop Dismissal ([`VoicePanel.tsx`](file:///H:/MJ/apps/desktop/src/components/voice/VoicePanel.tsx))
- Added `data-testid="voice-modal-overlay"` for testing and accessibility.
- Added backdrop click handler so clicking outside `.voice-card` cleanly ends the conversation without triggering background elements:
  ```tsx
  <div
    className="voice-overlay"
    role="dialog"
    aria-modal="true"
    aria-labelledby="voice-title"
    data-testid="voice-modal-overlay"
    onClick={(e) => {
      if (e.target === e.currentTarget) {
        handleClose();
      }
    }}
  >
  ```

---

## 3. Verification & Test Baseline

1. **TypeScript Verification:**
   - `pnpm --filter desktop exec tsc --noEmit` $\rightarrow$ **0 errors**.
2. **Vitest Unit Suite:**
   - `pnpm --filter desktop test` $\rightarrow$ **28 test files passed, 167 tests passed (100%)**:
     - Verified `VoicePanel` renders nothing when closed.
     - Verified microphone request handling and graceful error recovery.
     - Verified `End Conversation` and backdrop click trigger `onClose`.
3. **Playwright E2E Suite:**
   - `pnpm --filter desktop test:e2e` $\rightarrow$ **26 / 26 tests passed (100%)**:
     - `voice conversation modal opens above dimmed dashboard with dashboard elements remaining visible`:
       - Verified Dashboard (Chat, Orb, Readouts) remains mounted and visible in background.
       - Verified backdrop is translucent (`rgba(...)`).
       - Verified Voice modal is clearly readable above the backdrop.
       - Verified closing modal restores normal Dashboard interaction without resets.
4. **Production Build:**
   - `pnpm --filter desktop build` $\rightarrow$ **Built successfully in 2.71s**.
