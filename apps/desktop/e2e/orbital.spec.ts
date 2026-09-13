import { test, expect } from "@playwright/test";

test.describe("Orbital Studio 3D Particle Simulator E2E Suite", () => {
  test.beforeEach(async ({ page }) => {
    // Intercept all API calls made to backend port 8765
    await page.route(/.*:8765.*/, async (route) => {
      const url = route.request().url();

      if (url.includes("/health")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ status: "ok", service: "mj-engine" }),
        });
      }

      if (url.includes("/status")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            status: "ok",
            service: "mj-engine",
            env: "development",
            ai_configured: true,
            memory_count: 5,
          }),
        });
      }

      if (url.includes("/confirmations/pending")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ confirmations: [] }),
        });
      }

      if (url.includes("/sessions/default-session/messages") || url.includes("/sessions/default-session/history")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([]),
        });
      }

      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({}),
      });
    });
  });

  test("Orbital Studio opens from AppShell header navigation", async ({ page }) => {
    await page.goto("/");

    // 1. Verify Orbital Studio button exists in header
    const orbitalBtn = page.locator("#orbital-open-btn");
    await expect(orbitalBtn).toBeVisible();

    // 2. Click to open Orbital Studio
    await orbitalBtn.click();

    // 3. Verify Orbital Studio root workstation view opens
    const studioView = page.locator('[data-testid="orbital-studio-view"]');
    await expect(studioView).toBeVisible({ timeout: 5000 });

    // 4. Verify Brand Title in Header
    await expect(page.locator(".orbital-title")).toContainText("ORBITAL.IO");
  });

  test("Full simulator canvas renders and mounts WebGL element", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    // Canvas element exists and is visible
    const canvas = page.locator('[data-testid="orbital-simulator-canvas"]');
    await expect(canvas).toBeVisible();

    // Verify canvas dimensions
    const box = await canvas.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeGreaterThan(100);
    expect(box!.height).toBeGreaterThan(100);
  });

  test("Formation controls exist and all 5 formations can be selected", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    // Switch to FORMATIONS tab
    const navFormations = page.locator("#nav-formations");
    await expect(navFormations).toBeVisible();
    await navFormations.click();

    // Verify all 5 formation buttons
    const sphereBtn = page.locator("#shape-sphere");
    const torusBtn = page.locator("#shape-torus");
    const spiralBtn = page.locator("#shape-spiral");
    const helixBtn = page.locator("#shape-helix");
    const cubeBtn = page.locator("#shape-cube");

    await expect(sphereBtn).toBeVisible();
    await expect(torusBtn).toBeVisible();
    await expect(spiralBtn).toBeVisible();
    await expect(helixBtn).toBeVisible();
    await expect(cubeBtn).toBeVisible();

    // Select Torus
    await torusBtn.click();
    await expect(torusBtn).toHaveClass(/active/);

    // Select Spiral
    await spiralBtn.click();
    await expect(spiralBtn).toHaveClass(/active/);

    // Select Helix
    await helixBtn.click();
    await expect(helixBtn).toHaveClass(/active/);

    // Select Cube
    await cubeBtn.click();
    await expect(cubeBtn).toHaveClass(/active/);

    // Select Sphere
    await sphereBtn.click();
    await expect(sphereBtn).toHaveClass(/active/);
  });

  test("Physics controls exist and all 4 interaction modes can be selected", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    // Switch to PHYSICS tab
    const navPhysics = page.locator("#nav-physics");
    await expect(navPhysics).toBeVisible();
    await navPhysics.click();

    // Verify all 4 mode buttons
    const repelBtn = page.locator("#mode-repel");
    const attractBtn = page.locator("#mode-attract");
    const vortexBtn = page.locator("#mode-vortex");
    const noneBtn = page.locator("#mode-none");

    await expect(repelBtn).toBeVisible();
    await expect(attractBtn).toBeVisible();
    await expect(vortexBtn).toBeVisible();
    await expect(noneBtn).toBeVisible();

    // Select Attract
    await attractBtn.click();
    await expect(attractBtn).toHaveClass(/active/);

    // Select Vortex
    await vortexBtn.click();
    await expect(vortexBtn).toHaveClass(/active/);

    // Select Off
    await noneBtn.click();
    await expect(noneBtn).toHaveClass(/active/);

    // Select Repel
    await repelBtn.click();
    await expect(repelBtn).toHaveClass(/active/);

    // Verify Starfield toggle
    const starfieldToggle = page.locator("#toggle-gravitational-pull");
    await expect(starfieldToggle).toBeVisible();
    await starfieldToggle.click();
  });

  test("Palette controls exist and can switch color themes", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    // Switch to PALETTES tab
    const navPalettes = page.locator("#nav-palettes");
    await expect(navPalettes).toBeVisible();
    await navPalettes.click();

    // Verify palettes
    const orbitalTheme = page.locator("#theme-orbital");
    const cyanTheme = page.locator("#theme-cyan");
    const nebulaTheme = page.locator("#theme-nebula");
    const solarTheme = page.locator("#theme-solar");
    const emeraldTheme = page.locator("#theme-emerald");
    const cyberpunkTheme = page.locator("#theme-cyberpunk");

    await expect(orbitalTheme).toBeVisible();
    await expect(cyanTheme).toBeVisible();
    await expect(nebulaTheme).toBeVisible();
    await expect(solarTheme).toBeVisible();
    await expect(emeraldTheme).toBeVisible();
    await expect(cyberpunkTheme).toBeVisible();

    // Select Cyberpunk
    await cyberpunkTheme.click();
    await expect(cyberpunkTheme).toHaveClass(/active/);

    // Select Solar Flare
    await solarTheme.click();
    await expect(solarTheme).toHaveClass(/active/);
  });

  test("Presets exist and applying a preset updates particle configuration", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    // Switch to PRESETS tab
    const navPresets = page.locator("#nav-presets");
    await expect(navPresets).toBeVisible();
    await navPresets.click();

    // Verify curated presets
    const orbitalPreset = page.locator("#preset-orbital-core");
    const quantumPreset = page.locator("#preset-quantum-core");
    const solarPreset = page.locator("#preset-solar-supernova");
    const nebulaPreset = page.locator("#preset-cosmic-nebula");

    await expect(orbitalPreset).toBeVisible();
    await expect(quantumPreset).toBeVisible();
    await expect(solarPreset).toBeVisible();
    await expect(nebulaPreset).toBeVisible();

    // Apply Solar Flare preset
    await solarPreset.click();

    // Toast notification should show preset applied
    const toast = page.locator("#toast-notification");
    await expect(toast).toBeVisible();
    await expect(toast).toContainText("Applied preset: Solar Flare");
  });

  test("Action buttons: Detonate Wave, Reset Orientation, Capture Frame", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    // 1. Detonate Wave
    const detonateBtn = page.locator("#btn-detonate-shockwave");
    await expect(detonateBtn).toBeVisible();
    await detonateBtn.click();

    // 2. Reset Orientation
    const resetBtn = page.locator("#btn-reset-orientation");
    await expect(resetBtn).toBeVisible();
    await resetBtn.click();

    const toast = page.locator("#toast-notification");
    await expect(toast).toBeVisible();
    await expect(toast).toContainText("Camera orientation reset");

    // 3. Capture Frame
    const captureBtn = page.locator("#btn-capture-frame");
    await expect(captureBtn).toBeVisible();
    await captureBtn.click();
  });

  test("Sidebar toggle collapses and expands workstation controls", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    const sidebar = page.locator("#controls-sidebar");
    await expect(sidebar).toBeVisible();

    // Click toggle sidebar button
    const toggleBtn = page.locator("#btn-toggle-sidebar");
    await toggleBtn.click();
    await expect(sidebar).not.toBeVisible();

    // Re-expand sidebar
    await toggleBtn.click();
    await expect(sidebar).toBeVisible();
  });

  test("Studio can be closed to return cleanly to Assistant Dashboard", async ({ page }) => {
    await page.goto("/");
    await page.locator("#orbital-open-btn").click();

    const studioView = page.locator('[data-testid="orbital-studio-view"]');
    await expect(studioView).toBeVisible();

    // Click close button
    const closeBtn = page.locator("#btn-close-studio");
    await expect(closeBtn).toBeVisible();
    await closeBtn.click();

    // Studio closes and Assistant Dashboard is visible
    await expect(studioView).not.toBeVisible();
    await expect(page.locator(".app-title")).toHaveText("MJ");
  });

  test("Select Torus + Quantum Cyan, click Save, verify return to Dashboard and Dashboard reflects Torus + Cyan", async ({ page }) => {
    await page.goto("/");

    // Open Orbital Studio
    await page.locator("#orbital-open-btn").click();
    const studioView = page.locator('[data-testid="orbital-studio-view"]');
    await expect(studioView).toBeVisible();

    // Select Torus
    await page.locator("#nav-formations").click();
    const torusBtn = page.locator("#shape-torus");
    await torusBtn.click();
    await expect(torusBtn).toHaveClass(/active/);

    // Select Quantum Cyan
    await page.locator("#nav-palettes").click();
    const cyanThemeBtn = page.locator("#theme-cyan");
    await cyanThemeBtn.click();
    await expect(cyanThemeBtn).toHaveClass(/active/);

    // Click Save button
    const saveBtn = page.locator("#btn-save-orbital-config");
    await expect(saveBtn).toBeVisible();
    await saveBtn.click();

    // Verify confirmation toast
    const toast = page.locator("#toast-notification");
    await expect(toast).toBeVisible();
    await expect(toast).toContainText("Orbital configuration saved");

    // Studio should automatically return to Dashboard
    await expect(studioView).not.toBeVisible({ timeout: 5000 });

    // Main Dashboard immediately displays the selected orb/formation/theme
    const dashboardStage = page.locator('[data-testid="dashboard-stage"]');
    await expect(dashboardStage).toHaveAttribute("data-shape", "torus");
    await expect(dashboardStage).toHaveAttribute("data-theme", "cyan");

    const orbStage = page.locator('[data-testid="dashboard-orb-stage"]');
    await expect(orbStage).toHaveAttribute("data-shape", "torus");
    await expect(orbStage).toHaveAttribute("data-theme", "cyan");
  });

  test("Change formation and exit without Save does NOT overwrite Dashboard configuration", async ({ page }) => {
    await page.goto("/");

    // First save Torus + Cyan so we have a known baseline
    await page.locator("#orbital-open-btn").click();
    await page.locator("#nav-formations").click();
    await page.locator("#shape-torus").click();
    await page.locator("#nav-palettes").click();
    await page.locator("#theme-cyan").click();
    await page.locator("#btn-save-orbital-config").click();
    await expect(page.locator('[data-testid="orbital-studio-view"]')).not.toBeVisible({ timeout: 5000 });

    // Open Studio again, select Cube + Solar Flare
    await page.locator("#orbital-open-btn").click();
    await page.locator("#nav-formations").click();
    await page.locator("#shape-cube").click();
    await page.locator("#nav-palettes").click();
    await page.locator("#theme-solar").click();

    // Close WITHOUT clicking Save
    await page.locator("#btn-close-studio").click();
    await expect(page.locator('[data-testid="orbital-studio-view"]')).not.toBeVisible({ timeout: 5000 });

    // Dashboard must still have Torus and Cyan (unchanged!)
    const dashboardStage = page.locator('[data-testid="dashboard-stage"]');
    await expect(dashboardStage).toHaveAttribute("data-shape", "torus");
    await expect(dashboardStage).toHaveAttribute("data-theme", "cyan");
  });

  test("Saved configuration survives page reload / restart", async ({ page }) => {
    await page.goto("/");

    // Open Studio, select Helix + Cosmic Nebula, click Save
    await page.locator("#orbital-open-btn").click();
    await page.locator("#nav-formations").click();
    await page.locator("#shape-helix").click();
    await page.locator("#nav-palettes").click();
    await page.locator("#theme-nebula").click();
    await page.locator("#btn-save-orbital-config").click();
    await expect(page.locator('[data-testid="orbital-studio-view"]')).not.toBeVisible({ timeout: 5000 });

    // Verify Dashboard reflects Helix + Nebula
    const dashboardStage = page.locator('[data-testid="dashboard-stage"]');
    await expect(dashboardStage).toHaveAttribute("data-shape", "helix");
    await expect(dashboardStage).toHaveAttribute("data-theme", "nebula");

    // Reload page to simulate app restart
    await page.reload();

    // Dashboard still reflects Helix + Nebula
    await expect(page.locator('[data-testid="dashboard-stage"]')).toHaveAttribute("data-shape", "helix");
    await expect(page.locator('[data-testid="dashboard-stage"]')).toHaveAttribute("data-theme", "nebula");

    // Open Studio and verify Helix and Nebula are active controls
    await page.locator("#orbital-open-btn").click();
    await page.locator("#nav-formations").click();
    await expect(page.locator("#shape-helix")).toHaveClass(/active/);
    await page.locator("#nav-palettes").click();
    await expect(page.locator("#theme-nebula")).toHaveClass(/active/);
  });

  test("Multi-parameter sync: Spiral + Emerald + Vortex interaction + Starfield toggle reflects on Dashboard immediately upon Save", async ({ page }) => {
    await page.goto("/");

    // Open Orbital Studio
    await page.locator("#orbital-open-btn").click();
    const studioView = page.locator('[data-testid="orbital-studio-view"]');
    await expect(studioView).toBeVisible();

    // 1. Formation: Spiral
    await page.locator("#nav-formations").click();
    const spiralBtn = page.locator("#shape-spiral");
    await spiralBtn.click();
    await expect(spiralBtn).toHaveClass(/active/);

    // 2. Palette: Emerald
    await page.locator("#nav-palettes").click();
    const emeraldThemeBtn = page.locator("#theme-emerald");
    await emeraldThemeBtn.click();
    await expect(emeraldThemeBtn).toHaveClass(/active/);

    // 3. Physics: Vortex mode
    await page.locator("#nav-physics").click();
    const vortexBtn = page.locator("#mode-vortex");
    await vortexBtn.click();
    await expect(vortexBtn).toHaveClass(/active/);

    // Toggle Starfield OFF
    const starfieldToggle = page.locator("#toggle-gravitational-pull");
    await starfieldToggle.click();

    // Click SAVE
    const saveBtn = page.locator("#btn-save-orbital-config");
    await expect(saveBtn).toBeVisible();
    await saveBtn.click();

    // Studio closes and returns to Dashboard
    await expect(studioView).not.toBeVisible({ timeout: 5000 });

    // Dashboard stage immediately reflects all updated attributes
    const dashboardStage = page.locator('[data-testid="dashboard-stage"]');
    await expect(dashboardStage).toHaveAttribute("data-shape", "spiral");
    await expect(dashboardStage).toHaveAttribute("data-theme", "emerald");
    await expect(dashboardStage).toHaveAttribute("data-interaction", "vortex");
    await expect(dashboardStage).toHaveAttribute("data-starfield", "false");

    // Check orb stage
    const orbStage = page.locator('[data-testid="dashboard-orb-stage"]');
    await expect(orbStage).toHaveAttribute("data-shape", "spiral");
    await expect(orbStage).toHaveAttribute("data-theme", "emerald");
    await expect(orbStage).toHaveAttribute("data-interaction", "vortex");
    await expect(orbStage).toHaveAttribute("data-starfield", "false");
  });

  test("Dashboard Orb pointer interaction: cursor displays grab, dragging displays grabbing, and dragging does not select text or resize chat", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const stage = page.locator('[data-testid="dashboard-stage"]');
    await expect(stage).toBeVisible();

    const canvas = page.locator('[data-testid="dashboard-orb-canvas"]');
    await expect(canvas).toBeVisible();
    await expect(canvas).toHaveAttribute("data-interactive", "true");

    // Verify initial cursor is 'grab'
    const initialCursor = await canvas.evaluate((el) => window.getComputedStyle(el).cursor);
    expect(initialCursor).toBe("grab");

    const canvasBox = await canvas.boundingBox();
    expect(canvasBox).not.toBeNull();
    const centerX = canvasBox!.x + canvasBox!.width / 2;
    const centerY = canvasBox!.y + canvasBox!.height / 2;

    const chatCol = page.locator(".dashboard-chat-column");
    const initialChatBox = await chatCol.boundingBox();
    expect(initialChatBox).not.toBeNull();

    // 1. Move to Orb center and press down (start drag - center is completely clean)
    await page.mouse.move(centerX, centerY);
    await page.mouse.down();

    // Verify canvas or container has is-dragging state
    const isDraggingClass = await canvas.evaluate((el) =>
      el.classList.contains("is-dragging") || el.parentElement?.classList.contains("is-dragging")
    );
    expect(isDraggingClass).toBe(true);

    const grabbingCursor = await canvas.evaluate((el) => window.getComputedStyle(el).cursor);
    expect(grabbingCursor).toBe("grabbing");

    // 2. Drag horizontally & vertically
    await page.mouse.move(centerX + 60, centerY - 40, { steps: 5 });

    // 3. Release mouse
    await page.mouse.up();

    // Verify is-dragging is cleared and cursor returns to grab
    const afterUpCursor = await canvas.evaluate((el) => window.getComputedStyle(el).cursor);
    expect(afterUpCursor).toBe("grab");

    // 4. Verify Chat panel width remained untouched by Orb drag
    const afterChatBox = await chatCol.boundingBox();
    expect(Math.round(afterChatBox!.width)).toBe(Math.round(initialChatBox!.width));

    // 5. Verify no text on page got selected
    const selectedText = await page.evaluate(() => window.getSelection()?.toString() ?? "");
    expect(selectedText).toBe("");
  });

  test("Independent interactions: Chat resize handle and Orb drag operate independently", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const handle = page.locator('[data-testid="dashboard-resize-handle"]');
    const canvas = page.locator('[data-testid="dashboard-orb-canvas"]');
    const chatCol = page.locator(".dashboard-chat-column");

    await expect(handle).toBeVisible();
    await expect(canvas).toBeVisible();

    const initialChatBox = await chatCol.boundingBox();
    const handleBox = await handle.boundingBox();
    expect(initialChatBox).not.toBeNull();
    expect(handleBox).not.toBeNull();

    // 1. Drag the resize handle 50px right
    await page.mouse.move(handleBox!.x + handleBox!.width / 2, handleBox!.y + handleBox!.height / 2);
    await page.mouse.down();
    await page.mouse.move(handleBox!.x + 50, handleBox!.y + handleBox!.height / 2, { steps: 5 });
    await page.mouse.up();

    const resizedChatBox = await chatCol.boundingBox();
    expect(resizedChatBox!.width).toBeGreaterThan(initialChatBox!.width);

    // 2. Now drag the Orb canvas (clean center)
    const canvasBox = await canvas.boundingBox();
    expect(canvasBox).not.toBeNull();
    const orbCenterX = canvasBox!.x + canvasBox!.width / 2;
    await page.mouse.move(orbCenterX, canvasBox!.y + canvasBox!.height / 2);
    await page.mouse.down();
    await page.mouse.move(orbCenterX - 50, canvasBox!.y + canvasBox!.height / 2 + 30, { steps: 5 });
    await page.mouse.up();

    // Chat width must remain at resized width (unaffected by orb drag)
    const finalChatBox = await chatCol.boundingBox();
    expect(Math.round(finalChatBox!.width)).toBe(Math.round(resizedChatBox!.width));
  });
});
