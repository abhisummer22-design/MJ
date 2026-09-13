# MJ Desktop Resizable Chat Panel Implementation Report

**Date:** 2026-09-12  
**Target:** `apps/desktop`  
**Status:** COMPLETE & VERIFIED  

---

## 1. Overview & Architecture

A vertical, draggable resize handle has been implemented at the boundary between the **Chat panel** (LEFT) and **Center Orb panel** (CENTER):

```
┌─────────────────┬───┬───────────────────────────┬──────────────┐
│      CHAT       │ ◀ │            ORB            │    STATE     │
│   (resizable)   │ ▶ │       (auto-recentered)   │    WORK      │
│                 │ │ │                           │   MEMORY     │
│ [Message Input] │   │                           │  TIMELINE    │
└─────────────────┴───┴───────────────────────────┴──────────────┘
```

The user can drag the handle or use keyboard arrow keys to smoothly resize the Chat panel and Orb area in real time while maintaining strict architectural boundaries:
1. **Chat width expands/contracts** with the message input composer automatically adapting to 100% of the chat column width.
2. **Orb area contracts/expands** and automatically recenters its Three.js WebGL particle sphere without recreating the canvas or disposing geometries.
3. **Right Status sidebar remains strictly 300px** and is never moved outside the viewport.
4. **Responsive collapse** at `<=900px` hides the sidebar while retaining the resizable handle between Chat and Orb.
5. **Persistence** in `localStorage` restores the user's custom width across component re-renders, route navigation, and application restarts.

---

## 2. Technical Specifications

### 2.1 UI & Visual Design
- **Slim Divider:** 8px hit track containing a centered 1px guide line (`#16324f`) spanning the full height of the container.
- **Draggable Grip Pill:** Centered vertically with dimensions `18px × 36px`, rounded pill silhouette (`border-radius: 9999px`), dark futuristic backdrop (`#081225`), subtle border (`#1e3a5f`), and crisp SVG bidirectional chevrons (`◀ ▶`).
- **Interactive States:**
  - **Idle:** Subtle line and muted slate arrows (`#64748b`).
  - **Hover:** Cyan accent (`#38bdf8`), cursor `col-resize`, grip pill scales by `1.06x` with cyan glow.
  - **Dragging:** Bright cyan line (`#38bdf8`), grip pill scales by `1.1x` (`#7dd3fc`), global `user-select: none` and `col-resize` applied to `document.body` to prevent text selection.
  - **Focus-Visible:** Accessible cyan focus ring around the grip pill (`box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.5)`).

### 2.2 Dynamic Constraint Logic (`useDashboardResize.ts`)
```ts
export function calculateWidthLimits(containerWidth: number): WidthLimits {
  const safeContainerWidth = containerWidth > 0 ? containerWidth : 1200;
  const isSidebarVisible = safeContainerWidth > 900;
  const effectiveSidebarWidth = isSidebarVisible ? SIDEBAR_WIDTH : 0;
  const availableWorkspace = Math.max(0, safeContainerWidth - effectiveSidebarWidth - HANDLE_WIDTH);

  const min = CHAT_MIN_WIDTH; // 320px
  const maxByRatio = availableWorkspace * CHAT_MAX_RATIO; // 60%
  const maxByOrb = availableWorkspace - ORB_MIN_WIDTH; // leaves >= 350px for Orb
  const max = Math.max(min, Math.min(maxByRatio, maxByOrb));

  return { min, max, availableWorkspace };
}
```

### 2.3 CSS Grid Layout Definition (`dashboard.css`)
```css
.dashboard-body {
  position: relative;
  z-index: 2;
  flex: 1;
  display: grid;
  grid-template-columns: var(--chat-width, 380px) 8px minmax(350px, 1fr) 300px;
  min-height: 0;
  height: 100%;
  overflow: hidden;
  width: 100%;
}

@media (max-width: 900px) {
  .dashboard-body {
    grid-template-columns: var(--chat-width, 320px) 8px minmax(350px, 1fr);
  }

  .dashboard-readouts {
    display: none;
  }
}
```

### 2.4 Keyboard & ARIA Accessibility
The resize handle adheres to the W3C WAI-ARIA Window Splitter / Separator pattern:
- `role="separator"`
- `aria-orientation="vertical"`
- `aria-label="Resize Chat panel"`
- `aria-valuenow`: current chat width in pixels (e.g. `380`, `450`)
- `aria-valuemin`: `320`
- `aria-valuemax`: dynamic maximum based on available workspace
- `tabIndex={0}`
- Key bindings:
  - `ArrowLeft`: Decrease chat width by 16px.
  - `ArrowRight`: Increase chat width by 16px.
  - `Shift + ArrowLeft`: Decrease chat width by 48px.
  - `Shift + ArrowRight`: Increase chat width by 48px.
  - `Home`: Jump to minimum width (320px).
  - `End`: Jump to maximum allowable width.

---

## 3. Files Created & Modified

1. [`apps/desktop/src/hooks/useDashboardResize.ts`](file:///H:/MJ/apps/desktop/src/hooks/useDashboardResize.ts) *(New)*:
   - Encapsulates pointer drag event management with window listeners.
   - Computes dynamic clamping limits (`calculateWidthLimits`).
   - Handles keyboard arrow shortcuts and `localStorage` persistence under key `mj:dashboard:chat-width`.
2. [`apps/desktop/src/components/dashboard/DashboardPanel.tsx`](file:///H:/MJ/apps/desktop/src/components/dashboard/DashboardPanel.tsx):
   - Injected `bodyRef` and `useDashboardResize`.
   - Set CSS variable `--chat-width` on `.dashboard-body`.
   - Rendered the `.dashboard-resize-handle` separator with grip pill and SVG chevrons between Chat and Orb.
3. [`apps/desktop/src/components/dashboard/dashboard.css`](file:///H:/MJ/apps/desktop/src/components/dashboard/dashboard.css):
   - Configured 4-column grid template (`var(--chat-width, 380px) 8px minmax(350px, 1fr) 300px`).
   - Added styles for `.dashboard-resize-handle`, `.resize-handle-grip`, and `.resize-handle-arrows`.
   - Updated responsive queries for `<=900px` (2 columns + handle) and `<=600px` (vertical stack).
4. [`apps/desktop/src/test/dashboardLayout.test.tsx`](file:///H:/MJ/apps/desktop/src/test/dashboardLayout.test.tsx):
   - Added tests for 4-element layout order (`[chat, resizer, stage, readouts]`).
   - Added keyboard resizing tests (`ArrowLeft`, `ArrowRight`, `Shift` modifiers, minimum clamping).
   - Added `localStorage` persistence and hydration tests.
5. [`apps/desktop/e2e/smoke.spec.ts`](file:///H:/MJ/apps/desktop/e2e/smoke.spec.ts):
   - Added E2E browser test verifying mouse drag right (expanding chat, shrinking orb), mouse drag left, keyboard navigation, sidebar stability, and reload persistence.

---

## 4. Verification Matrix

| Verification Suite | Target | Executed | Passed | Status |
|---|---|:---:|:---:|:---:|
| **TypeScript Compiler** | `apps/desktop` (`tsc --noEmit`) | Full app | 0 errors | **PASS** |
| **Vitest Unit Tests** | `apps/desktop/src/test/` | 27 files | 160 passed | **PASS** |
| **Playwright E2E Tests** | `apps/desktop/e2e/` | 3 spec files | 22 passed | **PASS** |
| **Pytest Backend Tests** | `apps/mj-engine/mj/tests/unit` | Full unit suite | 993 passed | **PASS** |
| **Vite Production Build** | `apps/desktop` (`vite build`) | Production dist | Built in 2.84s | **PASS** |
