import { test, expect } from "@playwright/test";

test.describe("MJ Desktop UI Smoke Suite", () => {
  let pendingConfirmationItems: any[] = [];

  test.beforeEach(async ({ page }) => {
    pendingConfirmationItems = [];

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
          // A bare array, which is what the client actually asks for
          // (`request<ConfirmationItem[]>("/confirmations/pending")`). This fixture used to wrap it
          // in `{ confirmations: [...] }`, which the app correctly refused - so the seeded pending
          // confirmation never appeared and this test could only ever fail.
          body: JSON.stringify(pendingConfirmationItems),
        });
      }

      if (url.includes("/reject")) {
        pendingConfirmationItems = [];
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ status: "rejected" }),
        });
      }

      if (url.includes("/settings/ai-keys") || url.includes("/settings/keys")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            primary: { configured: true, key_preview: "sk-...1234", base_url: "http://127.0.0.1:8000" },
            groq: { configured: false, key_preview: null, base_url: "https://api.groq.com/openai/v1" },
            gemini: { configured: false, key_preview: null, base_url: "https://generativelanguage.googleapis.com" },
          }),
        });
      }

      if (url.includes("/preferences")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            preferences: {
              reply_language: "english",
              reply_style: "concise",
              voice_name: "Puck",
              wake_word: "hey mj",
              memory_capture_enabled: true,
              proactive_enabled: true,
              wake_word_enabled: false,
            },
            options: {
              reply_language: ["english", "hindi", "hinglish"],
              reply_style: ["concise", "detailed"],
              voice_name: ["Puck", "Charon", "Kore", "Fenrir", "Aoede"],
              wake_word: ["hey mj", "mj"],
            },
          }),
        });
      }

      if (url.includes("/proactive/suggestions")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ suggestions: [] }),
        });
      }

      if (url.includes("/memories")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ memories: [], total: 0 }),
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

  test("application loads and renders chat UI", async ({ page }) => {
    await page.goto("/");

    // 1. App Title & Badge
    await expect(page.locator(".app-title")).toHaveText("MJ");
    await expect(page.locator(".app-badge")).toHaveText("Assistant");

    // 2. Chat Input Area
    const inputArea = page.locator("textarea, input").first();
    await expect(inputArea).toBeVisible();
  });

  test("settings navigation opens and closes panel", async ({ page }) => {
    await page.goto("/");

    // 1. Click Settings Button in header
    const settingsButton = page.locator('button[aria-label="Open AI provider settings"]');
    await expect(settingsButton).toBeVisible();
    await settingsButton.click();

    // 2. Verify Settings Panel dialog is visible
    const settingsDialog = page.locator(".settings-card");
    await expect(settingsDialog).toBeVisible({ timeout: 5000 });
    await expect(page.locator("#settings-title")).toHaveText("AI Provider Settings");

    // 3. Close Settings Panel
    const closeButton = page.locator('button[aria-label="Close settings"]');
    await expect(closeButton).toBeVisible();
    await closeButton.click();

    // 4. Verify Settings Panel is closed
    await expect(settingsDialog).not.toBeVisible();
  });

  test("confirmation modal can be opened and closed", async ({ page }) => {
    // Seed pending confirmation
    pendingConfirmationItems = [
      {
        confirmation_id: "conf-smoke-001",
        task_id: "task-001",
        step_id: "step-001",
        tool_name: "system.file_operations",
        target: "C:/important/file.txt",
        risk_level: "HIGH",
        title: "File Deletion Confirmation",
        description: "Delete target file permanently?",
        arguments_summary: { path: "C:/important/file.txt" },
        status: "PENDING",
        created_at: new Date().toISOString(),
      },
    ];

    await page.goto("/");

    // 1. Wait for connection and confirmation modal to appear
    const modal = page.locator(".confirmation-card");
    await expect(modal).toBeVisible({ timeout: 10000 });
    await expect(page.locator("#confirmation-title")).toHaveText("File Deletion Confirmation");
    await expect(page.locator(".risk-badge")).toHaveText("HIGH RISK");

    // 2. Click Reject button to dismiss
    const rejectBtn = page.locator("button.btn-reject");
    await expect(rejectBtn).toBeVisible();
    await rejectBtn.click();

    // 3. Modal should disappear
    await expect(modal).not.toBeVisible();
  });

  test("voice mode activates inline inside dashboard with no modal popup or overlay", async ({ page }) => {
    await page.goto("/");

    // 1. Verify normal dashboard is visible initially
    const chatCol = page.locator(".dashboard-chat-column");
    const stageCol = page.locator(".dashboard-stage");
    const readoutsCol = page.locator(".dashboard-readouts");
    await expect(chatCol).toBeVisible();
    await expect(stageCol).toBeVisible();
    await expect(readoutsCol).toBeVisible();

    // Text composer visible initially
    const textInput = page.locator(".chat-input");
    await expect(textInput).toBeVisible();

    // 2. Click Start Voice Conversation button in header
    const voiceBtn = page.locator('button[aria-label="Start voice conversation"]');
    await expect(voiceBtn).toBeVisible();
    await voiceBtn.click();

    // 3. Verify NO modal overlay backdrop exists
    await expect(page.locator(".voice-overlay")).toHaveCount(0);

    // 4. Verify Voice panel activates inline inside the chat column
    const inlinePanel = page.locator('[data-testid="voice-inline-panel"]');
    await expect(inlinePanel).toBeVisible({ timeout: 5000 });
    await expect(chatCol.locator('[data-testid="voice-inline-panel"]')).toBeVisible();
    await expect(page.locator("#voice-title")).toHaveText("Voice");

    // 5. Verify Center Orb and Right readouts remain completely unobstructed & visible
    await expect(stageCol).toBeVisible();
    await expect(readoutsCol).toBeVisible();

    // 6. Verify header button indicates active voice state
    const activeVoiceBtn = page.locator('button[aria-label="End voice conversation"]');
    await expect(activeVoiceBtn).toBeVisible();
    await expect(activeVoiceBtn).toHaveClass(/active/);

    // 7. End Voice mode using End Conversation button
    const endBtn = inlinePanel.locator(".voice-end-btn");
    await expect(endBtn).toBeVisible();
    await endBtn.click();

    // 8. Verify Voice panel closes and normal chat input is restored
    await expect(inlinePanel).not.toBeVisible();
    await expect(textInput).toBeVisible();
    await expect(page.locator('button[aria-label="Start voice conversation"]')).toBeVisible();

    // 9. Dashboard layout remains completely intact
    await expect(chatCol).toBeVisible();
    await expect(stageCol).toBeVisible();
    await expect(readoutsCol).toBeVisible();
  });

  test("dashboard displays 3-column layout: chat on left, orb centered in middle, status on right", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const chatCol = page.locator(".dashboard-chat-column");
    const stageCol = page.locator(".dashboard-stage");
    const readoutsCol = page.locator(".dashboard-readouts");

    await expect(chatCol).toBeVisible();
    await expect(stageCol).toBeVisible();
    await expect(readoutsCol).toBeVisible();

    const chatBox = await chatCol.boundingBox();
    const stageBox = await stageCol.boundingBox();
    const readoutsBox = await readoutsCol.boundingBox();

    expect(chatBox).not.toBeNull();
    expect(stageBox).not.toBeNull();
    expect(readoutsBox).not.toBeNull();

    // Column ordering: Chat (Left) -> Orb (Center) -> Readouts (Right)
    expect(chatBox!.x).toBeLessThan(stageBox!.x);
    expect(stageBox!.x).toBeLessThan(readoutsBox!.x);

    // Orb width is generous
    expect(stageBox!.width).toBeGreaterThanOrEqual(300);

    // Composer is docked inside the chat column
    const inputArea = chatCol.locator(".chat-input");
    await expect(inputArea).toBeVisible();

    // Zero horizontal scrollbar across the window
    const hasHorizontalScroll = await page.evaluate(() => {
      return document.documentElement.scrollWidth > document.documentElement.clientWidth;
    });
    expect(hasHorizontalScroll).toBe(false);
  });

  test("responsive collapse: narrow viewport (<900px) hides right sidebar without horizontal scrolling", async ({ page }) => {
    await page.setViewportSize({ width: 850, height: 750 });
    await page.goto("/");

    const chatCol = page.locator(".dashboard-chat-column");
    const stageCol = page.locator(".dashboard-stage");
    const readoutsCol = page.locator(".dashboard-readouts");

    await expect(chatCol).toBeVisible();
    await expect(stageCol).toBeVisible();

    // Sidebar must collapse/hide under 900px
    await expect(readoutsCol).not.toBeVisible();

    // Zero horizontal scrollbar
    const hasHorizontalScroll = await page.evaluate(() => {
      return document.documentElement.scrollWidth > document.documentElement.clientWidth;
    });
    expect(hasHorizontalScroll).toBe(false);
  });

  test("draggable resize handle dynamically resizes Chat and Orb with keyboard and reload persistence", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const chatCol = page.locator(".dashboard-chat-column");
    const handle = page.locator('[data-testid="dashboard-resize-handle"]');
    const stageCol = page.locator(".dashboard-stage");
    const readoutsCol = page.locator(".dashboard-readouts");

    await expect(chatCol).toBeVisible();
    await expect(handle).toBeVisible();
    await expect(stageCol).toBeVisible();
    await expect(readoutsCol).toBeVisible();

    const initialChatBox = await chatCol.boundingBox();
    const initialStageBox = await stageCol.boundingBox();
    const initialReadoutsBox = await readoutsCol.boundingBox();
    const handleBox = await handle.boundingBox();

    expect(initialChatBox).not.toBeNull();
    expect(initialStageBox).not.toBeNull();
    expect(initialReadoutsBox).not.toBeNull();
    expect(handleBox).not.toBeNull();

    // 1. Drag RIGHT to widen Chat and shrink Orb
    await page.mouse.move(handleBox!.x + handleBox!.width / 2, handleBox!.y + handleBox!.height / 2);
    await page.mouse.down();
    await page.mouse.move(handleBox!.x + 80, handleBox!.y + handleBox!.height / 2);
    await page.mouse.up();

    const afterRightChatBox = await chatCol.boundingBox();
    const afterRightStageBox = await stageCol.boundingBox();
    const afterRightReadoutsBox = await readoutsCol.boundingBox();

    expect(afterRightChatBox!.width).toBeGreaterThan(initialChatBox!.width + 40);
    expect(afterRightStageBox!.width).toBeLessThan(initialStageBox!.width - 40);
    // Right status sidebar remains stable
    expect(Math.round(afterRightReadoutsBox!.width)).toBe(Math.round(initialReadoutsBox!.width));

    // 2. Drag LEFT to narrow Chat and widen Orb
    const newHandleBox = await handle.boundingBox();
    await page.mouse.move(newHandleBox!.x + newHandleBox!.width / 2, newHandleBox!.y + newHandleBox!.height / 2);
    await page.mouse.down();
    await page.mouse.move(newHandleBox!.x - 120, newHandleBox!.y + newHandleBox!.height / 2);
    await page.mouse.up();

    const afterLeftChatBox = await chatCol.boundingBox();
    const afterLeftStageBox = await stageCol.boundingBox();
    expect(afterLeftChatBox!.width).toBeLessThan(afterRightChatBox!.width - 50);
    expect(afterLeftStageBox!.width).toBeGreaterThan(afterRightStageBox!.width + 50);

    // 3. Keyboard accessibility: Focus handle and press ArrowRight
    await handle.focus();
    const widthBeforeKey = (await chatCol.boundingBox())!.width;
    await page.keyboard.press("ArrowRight");
    const widthAfterKey = (await chatCol.boundingBox())!.width;
    expect(widthAfterKey).toBeGreaterThan(widthBeforeKey);

    // 4. Persistence survives reload
    const widthBeforeReload = (await chatCol.boundingBox())!.width;
    await page.reload();
    await expect(handle).toBeVisible();
    const widthAfterReload = (await chatCol.boundingBox())!.width;
    expect(Math.round(widthAfterReload)).toBe(Math.round(widthBeforeReload));
  });

  test("typing 'clear chat' executes local command without calling AI and shows confirmation", async ({ page }) => {
    let deleteCalled = false;
    await page.route(/.*:8765\/sessions\/.*\/messages/, async (route) => {
      if (route.request().method() === "DELETE") {
        deleteCalled = true;
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ count: 0, status: "cleared" }),
        });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
    });

    await page.goto("/");

    const inputArea = page.locator(".chat-input");
    await expect(inputArea).toBeVisible();

    // Type "clear chat" and press Enter
    await inputArea.fill("clear chat");
    await inputArea.press("Enter");

    // Confirmation message should be rendered by assistant
    const assistantMessage = page.locator(".message-bubble.assistant .message-content");
    await expect(assistantMessage).toHaveText("Chat history cleared.");

    // Input area should be cleared and ready for next input
    await expect(inputArea).toHaveValue("");

    // Backend DELETE endpoint was reached
    expect(deleteCalled).toBe(true);

    // No warning banner or error notice
    await expect(page.locator(".error-banner")).not.toBeVisible();
    await expect(page.getByText("The AI provider returned no usable content for this request.")).not.toBeVisible();
  });
});
