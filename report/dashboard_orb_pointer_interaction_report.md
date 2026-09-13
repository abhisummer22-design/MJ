# Dashboard Orb Mouse/Pointer Interaction Implementation Report

## Overview
- **Objective:** Fix the main Dashboard Orb interaction so users can naturally orbit/rotate the 3D particle sphere using mouse/pointer dragging without interfering with UI overlays, the Chat resize handle, or the right sidebar.
- **Scope:**
  - Audit existing pointer event flow and overlay blocking.
  - Implement full pointer event handling (`pointerdown`, `pointermove`, `pointerup`, `pointercancel`, `pointerleave`) with pointer capture (`setPointerCapture` / `releasePointerCapture`).
  - Implement natural 3D orbit rotation (horizontal drag -> Y rotation, vertical drag -> clamped X tilt) with smooth damping.
  - Preserve automatic idle rotation when not dragging.
  - Ensure cursor feedback (`cursor: grab` on hover, `cursor: grabbing` on active/drag).
  - Ensure overlays (`.sphere-glow`, `.dashboard-ring`, `.dashboard-stage-status`) do not block pointer events with `pointer-events: none !important`.
  - Prevent unintended page scrolling and text selection with `touch-action: none` and `user-select: none`.

---

## 1. Audit & Root Cause Analysis
1. **Missing Pointer Interaction Handlers:**
   - In `apps/desktop/src/components/sphere/ParticleSphere.tsx`, only `pointermove` and `pointerleave` were attached, solely for vector field raycasting.
   - There were no `pointerdown`, `pointerup`, or `pointercancel` listeners.
   - Sphere orientation was locked to a sine wave on X and an automatic counter on Y, ignoring any drag interaction.
2. **Missing Cursor States:**
   - In `apps/desktop/src/components/dashboard/dashboard.css`, `.sphere-canvas` lacked `cursor: grab`, `touch-action: none`, and `user-select: none`.
   - There were no active dragging cursor rules (`cursor: grabbing`).
3. **Overlay Element Safety:**
   - While `.dashboard-ring` and `.dashboard-stage-status` had top-level `pointer-events: none`, child elements (`.dashboard-ring-arc`, `.dashboard-state`, etc.) did not explicitly specify `pointer-events: none !important;`, risking event interception on certain browser engines.

---

## 2. Implementation Details

### A. ParticleSphere WebGL Component (`apps/desktop/src/components/sphere/ParticleSphere.tsx`)
- **Pointer Capture & Tracking:**
  - Added pointer state tracking: `isDown`, `pointerId`, `lastX`, `lastY`.
  - On `pointerdown` (left button/primary pointer):
    - Invoked `canvas.setPointerCapture(e.pointerId)` to ensure smooth dragging even if cursor moves outside canvas boundaries.
    - Added `is-dragging` class to canvas and container.
    - Stopped propagation and prevented default browser text selection.
  - On `pointermove`:
    - Tracked delta horizontal movement (`deltaX`) and mapped it to horizontal orbit rotation (`rotationState.targetY += deltaX * 0.007`).
    - Tracked delta vertical movement (`deltaY`) and mapped it to vertical tilt (`rotationState.targetX += deltaY * 0.007`).
    - Clamped vertical tilt to `[-Math.PI / 2.2, Math.PI / 2.2]` to prevent gimbal inversion.
    - Vector field forces (repel/attract/vortex) are active when hovering (`!pointer.isDown`), ensuring drag rotation remains smooth.
  - On `pointerup` and `pointercancel`:
    - Released pointer capture with `canvas.releasePointerCapture(e.pointerId)`.
    - Cleared `isDown` and removed `is-dragging` class.
- **Rotation Engine in Animation Loop:**
  - Smooth damped interpolation on both X and Y:
    `rotationState.x += (rotationState.targetX - rotationState.x) * 0.12`
    `rotationState.y += (rotationState.targetY - rotationState.y) * 0.12`
  - Automatic idle rotation continues when `!pointer.isDown`:
    `rotationState.autoRotateY += configuredRotSpeed * (profile.rotationSpeed / 0.25) * delta`
  - Final rotation combines manual orbit with subtle idle sway:
    `points.rotation.x = rotationState.x + idleSway`
    `points.rotation.y = rotationState.y + rotationState.autoRotateY`

### B. Styling & Overlay Rules (`apps/desktop/src/components/dashboard/dashboard.css`)
- Added `cursor: grab`, `touch-action: none`, and `user-select: none` to `.sphere-canvas`.
- Added `cursor: grabbing !important` on `.sphere-canvas:active`, `.sphere-canvas.is-dragging`, and `.sphere-container.is-dragging`.
- Explicitly enforced `pointer-events: none !important` across all overlays (`.sphere-glow`, `.dashboard-ring`, `.dashboard-ring *`, `.dashboard-stage-status`, `.dashboard-stage-status *`).

---

## 3. Verification & Test Results
- **TypeScript Typecheck (`pnpm --filter desktop exec tsc --noEmit`):**
  - Result: 0 errors. Exit code 0.
- **Vitest Unit Tests (`pnpm --filter desktop test`):**
  - 28 test files passed (28/28).
  - 165 unit tests passed (165/165).
- **Playwright E2E Tests (`pnpm --filter desktop test:e2e`):**
  - 25 E2E tests passed (25/25) in 28.7s.
  - New E2E tests:
    1. *Dashboard Orb pointer interaction*: Verified initial `cursor: grab`, dragging `cursor: grabbing`, drag rotation execution, no text selection, and no inadvertent Chat resizing.
    2. *Independent interactions*: Verified the Chat resize handle and Orb drag operate independently without mutual interference.
- **Production Build (`pnpm --filter desktop build`):**
  - Built cleanly in 2.79s. Exit code 0.
