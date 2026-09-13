import { test, expect } from "@playwright/test";

test.describe("MJ Task Lifecycle and Unfinished Task Banner E2E", () => {
  let suggestionsList: any[] = [];
  let resumedTaskId: string | null = null;
  let cancelledTaskId: string | null = null;
  let retriedTaskId: string | null = null;
  let dismissedTaskId: string | null = null;

  test.beforeEach(async ({ page }) => {
    resumedTaskId = null;
    cancelledTaskId = null;
    retriedTaskId = null;
    dismissedTaskId = null;
    suggestionsList = [];

    // Route backend requests
    await page.route(/.*:8765.*/, async (route) => {
      const url = route.request().url();
      const method = route.request().method();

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
            memory_count: 0,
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
              voice_name: ["Puck"],
              wake_word: ["hey mj"],
            },
          }),
        });
      }

      if (url.includes("/proactive/suggestions")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            enabled: true,
            suggestions: suggestionsList,
          }),
        });
      }

      if (url.includes("/tasks/") && url.includes("/resume") && method === "POST") {
        const parts = url.split("/");
        resumedTaskId = parts[parts.indexOf("tasks") + 1];
        suggestionsList = suggestionsList.filter((s) => s.action_target !== resumedTaskId);
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ task_id: resumedTaskId, status: "COMPLETED", summary: "Resumed successfully" }),
        });
      }

      if (url.includes("/tasks/") && url.includes("/cancel") && method === "POST") {
        const parts = url.split("/");
        cancelledTaskId = parts[parts.indexOf("tasks") + 1];
        suggestionsList = suggestionsList.filter((s) => s.action_target !== cancelledTaskId);
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ task_id: cancelledTaskId, status: "CANCELLED", summary: "Task cancelled" }),
        });
      }

      if (url.includes("/tasks/") && url.includes("/retry") && method === "POST") {
        const parts = url.split("/");
        retriedTaskId = parts[parts.indexOf("tasks") + 1];
        suggestionsList = suggestionsList.filter((s) => s.action_target !== retriedTaskId);
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ task_id: retriedTaskId, status: "RUNNING", summary: "Retrying task" }),
        });
      }

      if (url.includes("/tasks/") && url.includes("/dismiss") && method === "POST") {
        const parts = url.split("/");
        dismissedTaskId = parts[parts.indexOf("tasks") + 1];
        suggestionsList = suggestionsList.filter((s) => s.action_target !== dismissedTaskId);
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ task_id: dismissedTaskId, status: "CANCELLED", summary: "Task dismissed" }),
        });
      }

      if (url.includes("/sessions/") && url.includes("/messages") && method === "DELETE") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ session_id: "default-session", deleted_count: 1, status: "cleared" }),
        });
      }

      if (url.includes("/confirmations/pending")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ confirmations: [] }),
        });
      }

      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
    });
  });

  test("resumable task displays Resume and Cancel options, and Resume functions", async ({ page }) => {
    suggestionsList = [
      {
        id: "task:task_resumable_1",
        kind: "resumable_task",
        title: "Unfinished task",
        detail: '"Open Calculator and check memory" stopped after 1 of 2 steps.',
        severity: "info",
        action: "resume_task",
        action_target: "task_resumable_1",
        secondary_action: "cancel_task",
        status: "PAUSED",
      },
    ];

    await page.goto("/");

    const strip = page.locator(".suggestions-strip");
    await expect(strip).toBeVisible({ timeout: 5000 });

    await expect(page.locator(".suggestion-title")).toHaveText("Unfinished task");
    await expect(page.locator(".suggestion-detail")).toContainText("stopped after 1 of 2 steps");

    const resumeBtn = page.locator(".suggestion-action-btn:has-text('Resume')");
    const cancelBtn = page.locator(".suggestion-cancel-btn:has-text('Cancel')");

    await expect(resumeBtn).toBeVisible();
    await expect(cancelBtn).toBeVisible();

    await resumeBtn.click();

    await expect(strip).not.toBeVisible();
    expect(resumedTaskId).toBe("task_resumable_1");
  });

  test("resumable task Cancel button cancels task and removes banner", async ({ page }) => {
    suggestionsList = [
      {
        id: "task:task_to_cancel",
        kind: "resumable_task",
        title: "Unfinished task",
        detail: '"Open browser" stopped after 1 of 3 steps.',
        severity: "info",
        action: "resume_task",
        action_target: "task_to_cancel",
        secondary_action: "cancel_task",
        status: "PAUSED",
      },
    ];

    await page.goto("/");

    const strip = page.locator(".suggestions-strip");
    await expect(strip).toBeVisible({ timeout: 5000 });

    const cancelBtn = page.locator(".suggestion-cancel-btn:has-text('Cancel')");
    await expect(cancelBtn).toBeVisible();

    await cancelBtn.click();

    await expect(strip).not.toBeVisible();
    expect(cancelledTaskId).toBe("task_to_cancel");
  });

  test("failed task displays Retry and Dismiss options, and Dismiss functions", async ({ page }) => {
    suggestionsList = [
      {
        id: "task:task_failed_1",
        kind: "failed_task",
        title: "Failed task",
        detail: '"system.find_window(executable_name=\'Discord\')" — Window not found.',
        severity: "warning",
        action: "retry_task",
        action_target: "task_failed_1",
        secondary_action: "dismiss_task",
        status: "FAILED",
      },
    ];

    await page.goto("/");

    const strip = page.locator(".suggestions-strip");
    await expect(strip).toBeVisible({ timeout: 5000 });

    await expect(page.locator(".suggestion-title")).toHaveText("Failed task");
    await expect(page.locator(".suggestion-detail")).toContainText("Window not found");

    const retryBtn = page.locator(".suggestion-retry-btn:has-text('Retry')");
    const dismissBtn = page.locator(".suggestion-secondary-btn:has-text('Dismiss')");

    await expect(retryBtn).toBeVisible();
    await expect(dismissBtn).toBeVisible();

    await dismissBtn.click();

    await expect(strip).not.toBeVisible();
    expect(dismissedTaskId).toBe("task_failed_1");
  });

  test("failed task Retry button re-executes task", async ({ page }) => {
    suggestionsList = [
      {
        id: "task:task_retry_1",
        kind: "failed_task",
        title: "Failed task",
        detail: '"system.open_application(Discord)" — Application not found.',
        severity: "warning",
        action: "retry_task",
        action_target: "task_retry_1",
        secondary_action: "dismiss_task",
        status: "FAILED",
      },
    ];

    await page.goto("/");

    const strip = page.locator(".suggestions-strip");
    await expect(strip).toBeVisible({ timeout: 5000 });

    const retryBtn = page.locator(".suggestion-retry-btn:has-text('Retry')");
    await expect(retryBtn).toBeVisible();

    await retryBtn.click();

    await expect(strip).not.toBeVisible();
    expect(retriedTaskId).toBe("task_retry_1");
  });

  test("clear chat refreshes task observer and reconciles state without deleting active tasks", async ({ page }) => {
    suggestionsList = [
      {
        id: "task:task_active_1",
        kind: "failed_task",
        title: "Failed task",
        detail: '"system.find_window(active)" — Needs attention.',
        severity: "warning",
        action: "retry_task",
        action_target: "task_active_1",
        secondary_action: "dismiss_task",
        status: "FAILED",
      },
    ];

    await page.goto("/");

    const strip = page.locator(".suggestions-strip");
    await expect(strip).toBeVisible({ timeout: 5000 });
    await expect(page.locator(".suggestion-detail")).toContainText("Needs attention");

    // Send clear chat
    const inputArea = page.locator(".chat-input");
    await expect(inputArea).toBeVisible();
    await inputArea.fill("clear chat");
    await inputArea.press("Enter");

    // Chat history cleared message appears
    const assistantMessage = page.locator(".message-bubble.assistant .message-content");
    await expect(assistantMessage).toHaveText("Chat history cleared.");

    // The genuinely active task remains visible
    await expect(strip).toBeVisible();
    await expect(page.locator(".suggestion-detail")).toContainText("Needs attention");

    // Now dismiss it
    const dismissBtn = page.locator(".suggestion-secondary-btn:has-text('Dismiss')");
    await dismissBtn.click();
    await expect(strip).not.toBeVisible();
    expect(dismissedTaskId).toBe("task_active_1");

    // Refresh page - dismissed task must not return
    await page.reload();
    await expect(strip).not.toBeVisible();

    // Send clear chat again on clean dashboard - dismissed task must never return
    const inputAfter = page.locator(".chat-input");
    await expect(inputAfter).toBeVisible();
    await inputAfter.fill("clear chat");
    await inputAfter.press("Enter");
    const assistantMessageAfter = page.locator(".message-bubble.assistant .message-content");
    await expect(assistantMessageAfter).toHaveText("Chat history cleared.");
    await expect(strip).not.toBeVisible();
  });
});
