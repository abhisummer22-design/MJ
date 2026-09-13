# Orbital Simulator Audit & Integration Architecture Report

**Date:** September 12, 2026  
**Source of Truth:** `G:\particle-sphere`  
**Target Repository:** `H:\MJ` (`apps/desktop`)  
**Status:** Audit Complete — Ready for Safe Integration  

---

## 1. Executive Summary

A comprehensive inspection of the standalone Orbital Simulator codebase at `G:\particle-sphere` was conducted and compared against the existing MJ desktop application at `H:\MJ\apps/desktop`.

The current MJ desktop application includes only a minimal, stripped-down particle sphere (`apps/desktop/src/components/sphere/ParticleSphere.tsx`) running 6,000 particles locked to a single sphere shape and reacting passively to assistant states (idle, thinking, speaking, offline). The true Orbital Simulator from `G:\particle-sphere` is an interactive high-performance WebGL particle workstation capable of rendering up to 35,000 particles across 5 distinct morph formations (Sphere, Torus, Spiral, Helix, Cube), 4 cursor interaction physics modes (Repel, Attract, Vortex, Off), 9 celestial color palettes, 7 curated presets, dynamic shockwave detonation, frame capture, audio reactivity, and rich telemetry HUD controls.

This report establishes the baseline, catalogs all source capabilities, details the architectural differences, and outlines a zero-regression, stepwise integration plan into the MJ desktop application.

---

## 2. Complete File Structure of Orbital Simulator (`G:\particle-sphere`)

```text
G:\particle-sphere/
├── .claude/
├── assets/
│   └── .aistudio/
│       └── .gitignore
├── .env.example
├── .gitignore
├── index.html                    # Base HTML with Google Fonts (Plus Jakarta Sans, JetBrains Mono)
├── metadata.json
├── package.json                  # Dependencies: three, lucide-react, motion, tailwindcss v4, vite
├── tsconfig.json                 # TypeScript compiler options
├── vite.config.ts                # Vite config with React & Tailwind plugins
└── src/
    ├── main.tsx                  # React 19 root mount with StrictMode
    ├── index.css                 # Tailwind CSS entry
    ├── App.tsx                   # Top-level state orchestration, keyboard shortcuts & layout
    ├── types.ts                  # Type definitions for morphs, physics, palettes, configs, presets
    ├── presets.ts                # 7 Curated preset configurations
    ├── utils/
    │   └── math.ts               # Simplex 3D noise, 5 formation point generators, glow texture, palettes
    └── components/
        ├── AudioReactor.ts       # Web Audio API mic analyser + synthetic harmonic beat generator
        ├── ParticleSphereCanvas.tsx # Three.js WebGL canvas, particle engine, physics & render loop
        └── ControlsPanel.tsx     # Header, collapsible sidebar HUD, floating badges, action bar, footer
```

---

## 3. Detailed Features & Capabilities Analysis

### A. Particle Engine & WebGL Pipeline (`ParticleSphereCanvas.tsx`, `math.ts`)
1. **Buffer Architecture:**
   - Single `THREE.BufferGeometry` managing parallel `Float32Array` buffers:
     - `position` (size: `N * 3`): Active rendering coordinates updated every frame.
     - `color` (size: `N * 3`): Per-particle RGB vertex color attribute.
     - `basePositions` (size: `N * 3`): Resting coordinates of the active formation.
     - `targetPositions` (size: `N * 3`): Destination coordinates during shape morph transitions.
     - `velocities` (size: `N * 3`): Kinetic velocity vectors subjected to damping and spring restoration.
2. **Procedural Soft Glow Texture:**
   - Generated dynamically via 2D Canvas (`128x128`) using a multi-stop radial gradient with high-intensity core (`rgba(255,255,255,1.0)` -> `0.85` -> `0.35` -> `0.08` -> `0`).
   - Rendered using `THREE.PointsMaterial` with `THREE.AdditiveBlending`, `depthWrite: false`, and `vertexColors: true`.
3. **High-Density Particle Scaling:**
   - Adjustable particle density from 3,000 to 35,000 particles (default 16,000) at 60 FPS.
   - Point size dynamically attenuated and scaled with `window.devicePixelRatio`.
4. **Background Starfield:**
   - 1,200 distant stars randomly distributed in a spherical shell ($r \in [25, 70]$) with slow orbital drift.

### B. Mathematical Formation Algorithms (`utils/math.ts`)
1. **Sphere (`getSpherePoints`):** Fibonacci spiral distribution using golden angle $\phi = \pi(\sqrt{5} - 1)$ for uniform non-clustering coverage.
2. **Torus (`getTorusPoints`):** Parametric toroidal surface equation ($R = 3.2, r = 1.2$).
3. **Spiral Galaxy (`getSpiralPoints`):** Dual logarithmic spiral arms with radial height expansion.
4. **Biomorphic DNA Helix (`getHelixPoints`):** Dual intertwined helical strands with intermittent bridging rung particles.
5. **Cube Boundary (`getCubePoints`):** Uniform distribution across the 6 planar boundary faces of a 3D box ($size = 4.2$).
6. **Smoothstep Morph Interpolation:** Non-linear cubic easing ($t^2(3 - 2t)$) transitioning particles between geometries without tearing.

### C. Physics Simulation Modes (`ParticleSphereCanvas.tsx`)
1. **Fast 3D Simplex Noise:** Custom 512-byte permutation table calculating 3D noise vector displacement per vertex.
2. **Harmonic Pulse:** Radial breathing oscillation modulated by frequency and audio reactivity.
3. **Cursor Vector Field:**
   - Raycasted 3D plane projection tracking pointer coordinates.
   - **Repel:** Inverse-distance repulsive force pushing particles outward.
   - **Attract:** Gravitational pull drawing particles toward the pointer.
   - **Vortex:** Perpendicular cyclone swirl force creating spiraling turbulence.
   - **Off / None:** Unperturbed particle field.
4. **Shockwave Detonation:** High-velocity expanding spherical impulse wave ($speed = 12$, $maxRadius = 10$) causing explosive particle dispersal followed by spring recovery.
5. **Spring Damper Dynamics:** Hooke's law spring return ($k = 0.08$) with velocity damping ($0.88$) providing organic fluidity.

### D. Audio Reactivity Engine (`AudioReactor.ts`)
1. **Web Audio API:** Real-time microphone frequency decomposition via `AnalyserNode` (FFT size 256, smoothing 0.8).
2. **3-Band Spectral Extraction:** Normalized calculation of Bass (0-15%), Mid (15-55%), and Treble (55-100%).
3. **Synthetic Atmospheric Heartbeat:** Autonomous rhythmic pulse beat ($beat = \sin(\text{phase})^6$) when microphone input is disabled or unavailable.

### E. Celestial Palettes & Curated Presets (`presets.ts`, `types.ts`, `math.ts`)
1. **9 Celestial Palettes:**
   - *Orbital Cobalt* (`#60a5fa`, `#2563eb`, `#ffffff`)
   - *Quantum Cyan* (`#00f7ff`, `#0077ff`, `#ffffff`)
   - *Cosmic Nebula* (`#ec4899`, `#8b5cf6`, `#38bdf8`)
   - *Solar Flare* (`#f59e0b`, `#ef4444`, `#fef08a`)
   - *Aurora Emerald* (`#10b981`, `#06b6d4`, `#a7f3d0`)
   - *Cyberpunk Neon* (`#f43f5e`, `#a855f7`, `#06e6ff`)
   - *Monochrome Opal* (`#ffffff`, `#cbd5e1`, `#64748b`)
   - *Fire & Ice* (`#ff4500`, `#00bfff`, `#fffafa`)
   - *Holo Spectrum* (`#ff007f`, `#7928ca`, `#00dfd8`)
2. **7 Curated Presets:**
   - Orbital Kernel, Quantum Core, Solar Flare, Cosmic Nebula, Cyber Vortex, Biomorphic DNA, Zen Monolith.

### F. Controls, Telemetry HUD & Interaction (`ControlsPanel.tsx`, `App.tsx`)
1. **Top Header:** Brand logo, navigation tabs (SIMULATOR, FORMATIONS, PHYSICS, PALETTES, PRESETS), V-Sync / latency telemetry, panel toggles, fullscreen button.
2. **Workstation Sidebar:** Comprehensive sliders and toggle switches for all particle, noise, physics, formation, and palette properties.
3. **Floating Overlays & Badges:** Perspective mode, live particle count badge, active vector field indicator.
4. **Bottom Floating Action Bar:**
   - `CAPTURE FRAME`: Instant high-resolution PNG snapshot download.
   - `DETONATE WAVE`: Triggers explosive shockwave pulse.
   - `RESET ORIENTATION`: Re-centers camera coordinates and zoom distance.
5. **Technical Status Footer:** Operational status, Node ID, live uptime counter, memory/temp telemetry, API version.
6. **Keyboard Shortcuts:** `Space` (Shockwave), `H` (Sidebar toggle), `F` (Fullscreen), `R` (Camera reset).

---

## 4. Architectural Comparison: MJ vs Standalone Simulator

| Dimension | Standalone Simulator (`G:\particle-sphere`) | Current MJ (`apps/desktop/src/components/sphere`) |
| :--- | :--- | :--- |
| **Particle Density** | 3,000 – 35,000 (default 16,000) | Hardcoded 6,000 particles |
| **Formations** | 5 (Sphere, Torus, Spiral, Helix, Cube) | 1 (Fixed Sphere only) |
| **Physics Modes** | Repel, Attract, Vortex, None, Shockwave, Starfield | Passive noise breathing only |
| **Interactivity** | Direct mouse vector field, 3D raycasting, drag orbit, wheel zoom | Non-interactive background render |
| **Audio Reactivity** | Real mic FFT analysis + synthetic pulse fallback | Disabled |
| **Palettes & Presets**| 9 Celestial Palettes + 7 Presets | 4 MJ state tints (idle, thinking, speaking, offline) |
| **Control UI** | Full HUD workstation: header, sidebar, floating actions, telemetry | None (embedded inside tiny card stage) |
| **Snapshot & Export** | High-res WebGL frame export to PNG | None |
| **Test Environment** | Standalone Vite / Browser | Vitest with jsdom (mocked WebGL/Canvas) |

---

## 5. Integration Architecture Plan for MJ

### Guiding Principles & Invariants:
1. **Preserve Current Baseline:** All 1,076 backend tests, 151 frontend tests, and 3 Playwright tests must remain 100% passing.
2. **Clean Modularity:** Keep the full Orbital Simulator cleanly encapsulated in `apps/desktop/src/components/simulator/` (or enhanced `sphere/`).
3. **Dual Mode / Multi-View Support:**
   - **Assistant Mode (Dashboard):** Provides the ambient, lightweight visual feedback for MJ assistant activity.
   - **Full Simulator Mode (Orbital Studio):** Provides the complete, unconstrained interactive 3D particle workstation with full controls, formations, physics, shockwaves, palettes, and HUD.
4. **Safe Dependencies:**
   - `three` (^0.185.1) is already present in `apps/desktop`.
   - Install `lucide-react` or incorporate high-fidelity inline SVGs to match all simulator UI controls without bundling unnecessary heavy packages.
5. **Robust Resource Teardown:**
   - Implement complete cleanup (`geometry.dispose()`, `material.dispose()`, `texture.dispose()`, `renderer.dispose()`) to guarantee zero memory leaks in the Tauri desktop environment.
6. **Test Isolation:**
   - Vitest runs under `jsdom` where WebGL contexts are mocked; ensure all canvas initializations degrade gracefully without crashing test suites.

---

## 6. Actionable Implementation Breakdown

1. **Step 1: Dependency & Asset Preparation**
   - Add `lucide-react` to `apps/desktop/package.json`.
   - Verify `pnpm install` and ensure test baseline is unaffected.

2. **Step 2: Port Mathematical & Core Engine Files**
   - Port `types.ts` -> `apps/desktop/src/components/simulator/types.ts`.
   - Port `presets.ts` -> `apps/desktop/src/components/simulator/presets.ts`.
   - Port `math.ts` -> `apps/desktop/src/components/simulator/utils/math.ts`.
   - Port `AudioReactor.ts` -> `apps/desktop/src/components/simulator/AudioReactor.ts`.

3. **Step 3: Port WebGL Canvas & Rendering Engine**
   - Port `ParticleSphereCanvas.tsx` -> `apps/desktop/src/components/simulator/ParticleSphereCanvas.tsx`.
   - Add WebGL safety fallback check for headless/test environments.

4. **Step 4: Port Controls Panel & UI Overlays**
   - Port `ControlsPanel.tsx` -> `apps/desktop/src/components/simulator/ControlsPanel.tsx`.
   - Integrate simulator styling with MJ desktop dark theme design system.

5. **Step 5: Port Top-Level Simulator View & Navigation Integration**
   - Create `OrbitalSimulatorView.tsx` in `apps/desktop/src/components/simulator/`.
   - Add dedicated navigation button or modal view in `AppShell.tsx` (e.g., `🪐 Orbital Studio`).
   - Connect MJ activity profiles so the simulator can synchronize with live assistant states or run freeform simulations.

6. **Step 6: Verification & Test Suite Execution**
   - Run Vitest: `pnpm test:desktop` (must maintain 151+ passed).
   - Run Pytest: `uv run --package mj-engine pytest` (1,076 passed).
   - Run Typecheck: `pnpm typecheck` (0 errors).
   - Run Build: `pnpm build:desktop`.
   - Add Playwright E2E spec: `apps/desktop/e2e/orbital.spec.ts` verifying canvas mount, control toggles, and formation switching.
   - Run Playwright: `pnpm test:e2e`.
