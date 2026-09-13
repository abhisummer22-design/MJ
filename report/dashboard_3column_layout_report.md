# MJ Desktop 3-Column Dashboard Layout Report

**Date:** 2026-09-12  
**Target:** `apps/desktop`  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

The desktop application dashboard layout has been updated to a true 3-column architecture:
- **LEFT COLUMN:** Chat / Conversation stream with independent vertical scroll and the message composer (`InputBar`) docked directly at the bottom.
- **CENTER COLUMN:** 3D Particle Sphere / Assistant Visualization (`ParticleSphere`) centered horizontally and vertically, functioning as the primary visual focal point with generous width.
- **RIGHT COLUMN:** Compact Status Sidebar (300px wide, conforming to the 280–330px requirement) displaying only `STATE`, `WORK`, `MEMORY`, and `TIMELINE`.

The layout is built with pure CSS Grid and Flexbox (no absolute-positioning hacks or fragile offsets), guarantees zero horizontal scrollbar across the entire desktop window, and gracefully collapses the right sidebar when the viewport width is `<900px`.

---

## 2. Layout Architecture & Specs

### 2.1 CSS Grid Specification
```css
.dashboard-body {
  position: relative;
  z-index: 2;
  flex: 1;
  display: grid;
  grid-template-columns: minmax(280px, 1fr) minmax(340px, 1.3fr) 300px;
  min-height: 0;
  height: 100%;
  overflow: hidden;
  width: 100%;
}

@media (min-width: 1100px) {
  .dashboard-body {
    grid-template-columns: minmax(320px, 1fr) minmax(400px, 1.3fr) 300px;
  }
}
```

### 2.2 Column Breakdown

```
┌─────────────────────────┬─────────────────────────────┬─────────────────────────┐
│       LEFT COLUMN       │        CENTER COLUMN        │      RIGHT COLUMN       │
│      (Chat & Input)     │      (Orb Visualization)    │     (Status Sidebar)    │
├─────────────────────────┼─────────────────────────────┼─────────────────────────┤
│ • Proactive Suggestions │ • 3D WebGL Particle Sphere  │ • STATE                 │
│ • Task Progress Banner  │   (Three.js, 6000 pts)      │   - Status, Detail,     │
│ • Scrollable ChatArea   │ • Dual Counter-Rotating Arcs│     Engine status       │
│   (independent scroll)  │ • Centered Ambient Glow     │ • WORK                  │
│ • Docked Message Input  │ • Holographic Status Badge  │   - Active task & steps │
│   (InputBar composer)   │   and Caption at bottom     │   - Awaiting approval   │
│                         │                             │   - Messages count      │
│                         │                             │   - Task progress bar   │
│                         │                             │ • MEMORY                │
│                         │                             │   - Recent memories     │
│                         │                             │ • TIMELINE              │
│                         │                             │   - Activity history    │
│                         │                             │   - State legend        │
│                         │                             │ • LAST ERROR (if any)   │
└─────────────────────────┴─────────────────────────────┴─────────────────────────┘
```

### 2.3 Responsive Collapse Behavior
- **Viewport > 900px:** Full 3-column experience with independent scrolling in the chat and readout columns.
- **Viewport <= 900px:** Right status sidebar is hidden (`display: none;`), allocating all horizontal space to the Chat and Orb (`grid-template-columns: minmax(280px, 1fr) minmax(320px, 1.2fr);`), preventing cramped text and avoiding horizontal scrollbars.
- **Viewport <= 600px:** Stage stacks vertically above the chat (`grid-template-columns: 1fr; grid-template-rows: 240px 1fr;`) with the sidebar remaining hidden.

---

## 3. Files Modified & Added

1. [`apps/desktop/src/components/layout/AppShell.tsx`](file:///H:/MJ/apps/desktop/src/components/layout/AppShell.tsx):
   - Changed `footer` prop from required to optional: `footer?: React.ReactNode`.
   - Conditionally rendered `{footer && <footer className="app-footer">{footer}</footer>}` so that omitting a global footer frees the entire viewport height for the dashboard.
2. [`apps/desktop/src/components/dashboard/DashboardPanel.tsx`](file:///H:/MJ/apps/desktop/src/components/dashboard/DashboardPanel.tsx):
   - Added optional `chatInput?: React.ReactNode` prop to `DashboardPanelProps`.
   - Restructured `.dashboard-body` to eliminate `.dashboard-hud` and directly render the 3 columns:
     - Left: `.dashboard-chat-column` containing `{children}` (messages) and docked `{chatInput}`.
     - Center: `.dashboard-stage` with centered Three.js particle orb and status indicator.
     - Right: `.dashboard-readouts` containing only status cards (`STATE`, `WORK`, `MEMORY`, `TIMELINE`).
3. [`apps/desktop/src/App.tsx`](file:///H:/MJ/apps/desktop/src/App.tsx):
   - Removed `footer` prop from `AppShell`.
   - Passed `InputBar` to `DashboardPanel` via `chatInput` prop.
4. [`apps/desktop/src/components/dashboard/dashboard.css`](file:///H:/MJ/apps/desktop/src/components/dashboard/dashboard.css):
   - Defined 3-column CSS Grid on `.dashboard-body`.
   - Styled `.dashboard-chat-column`, `.dashboard-chat-body`, and `.dashboard-chat-input-wrapper`.
   - Styled `.dashboard-stage` and `.dashboard-stage-status` for centered orb visualization.
   - Styled `.dashboard-readouts` at 300px width with vertical auto-scrolling.
   - Configured responsive collapse media queries (`max-width: 900px` and `max-width: 600px`).
5. [`apps/desktop/src/test/dashboardLayout.test.tsx`](file:///H:/MJ/apps/desktop/src/test/dashboardLayout.test.tsx):
   - Added 4 unit tests verifying column ordering, chat input docking, readout sidebar contents, and full App mounting.
6. [`apps/desktop/e2e/smoke.spec.ts`](file:///H:/MJ/apps/desktop/e2e/smoke.spec.ts):
   - Added 2 E2E browser tests verifying bounding box left-to-right geometry, generous orb sizing, composer docking, and responsive collapse under 900px with zero horizontal scroll.

---

## 4. Test Verification Results

| Suite | Tests Executed | Passed | Failed | Status |
|---|:---:|:---:|:---:|:---:|
| **TypeScript Typecheck** (`tsc --noEmit`) | Desktop app | 0 errors | 0 errors | PASS |
| **Vitest Unit Tests** | 27 files | 158 passed | 0 | PASS |
| **Playwright E2E Tests** | 3 files | 21 passed | 0 | PASS |
| **Vite Production Build** | Production bundle | Built in 2.79s | 0 | PASS |

All existing functionality remains 100% operational:
- Orbital Studio 3D Particle Simulator (`orbital.spec.ts` 12/12 passing).
- Task Lifecycle & Unfinished Task Banners (`tasks.spec.ts` 4/4 passing).
- Smoke suite & Layout tests (`smoke.spec.ts` 5/5 passing).
