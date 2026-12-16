import { expect, test } from "@playwright/test";

import {
  createDraftViaApi,
  ensureModelConfigured,
  runStateHelper,
  waitForSucceeded,
} from "./support";

test.beforeEach(async ({ page }) => {
  await ensureModelConfigured(page);
});

test("SSE disconnect reconnects with Last-Event-ID and backfills events without duplicates", async ({
  page,
}) => {
  const streamRequests: { url: string; lastEventId: string | null }[] = [];
  await page.route("**/events/stream*", async (route) => {
    const request = route.request();
    streamRequests.push({
      url: request.url(),
      lastEventId: request.headers()["last-event-id"] ?? null,
    });
    if (streamRequests.length === 1) {
      await route.abort("failed");
      return;
    }
    await route.continue();
  });

  const taskId = await createDraftViaApi(page, { title: "E2E SSE 重连" });
  await page.goto(`/app/tasks/${taskId}`);
  await page.getByRole("button", { name: "开始任务" }).click();
  const approve = page.getByRole("button", { name: "批准并执行" });
  await expect(approve).toBeVisible({ timeout: 30_000 });
  await expect
    .poll(() => streamRequests.length, { timeout: 15_000 })
    .toBeGreaterThan(1);
  const firstCursor = Number(streamRequests[0].lastEventId);
  const secondCursor = Number(streamRequests[1].lastEventId);
  expect(Number.isFinite(firstCursor)).toBe(true);
  expect(secondCursor).toBeGreaterThanOrEqual(firstCursor);
  expect(streamRequests[1].url).toContain(`after_id=${secondCursor}`);

  await approve.click();
  await waitForSucceeded(page);
  await expect(page.getByText("运行结束").first()).toBeVisible();
  const eventIds = await page
    .locator('[data-testid="event-item"]')
    .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-event-id")));
  expect(eventIds.length).toBeGreaterThan(5);
  expect(new Set(eventIds).size).toBe(eventIds.length);
});

test("double-clicking approve sends exactly one confirm request", async ({ page }) => {
  let confirmRequests = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/confirm")) {
      confirmRequests += 1;
    }
  });
  const taskId = await createDraftViaApi(page, { title: "E2E 双击批准" });
  await page.goto(`/app/tasks/${taskId}`);
  await page.getByRole("button", { name: "开始任务" }).click();
  await expect(page.getByRole("button", { name: "批准并执行" })).toBeVisible({
    timeout: 30_000,
  });
  await page.evaluate(() => {
    const button = Array.from(document.querySelectorAll("button")).find((item) =>
      item.textContent?.includes("批准并执行"),
    );
    if (!(button instanceof HTMLButtonElement)) {
      throw new Error("approve button not found");
    }
    button.click();
    button.click();
  });
  await waitForSucceeded(page);
  expect(confirmRequests).toBe(1);
});

test("double-clicking resume on an interrupted run sends exactly one resume request", async ({
  page,
}) => {
  let resumeRequests = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/resume")) {
      resumeRequests += 1;
    }
  });
  const { task_id: taskId } = runStateHelper("interrupted");
  await page.goto(`/app/tasks/${taskId}`);
  await expect(page.getByRole("button", { name: /恢复任务/ })).toBeVisible();
  await page.evaluate(() => {
    const button = Array.from(document.querySelectorAll("button")).find((item) =>
      item.textContent?.includes("恢复任务"),
    );
    if (!(button instanceof HTMLButtonElement)) {
      throw new Error("resume button not found");
    }
    button.click();
    button.click();
  });
  await expect(page.getByRole("button", { name: "批准并执行" })).toBeVisible({
    timeout: 30_000,
  });
  expect(resumeRequests).toBe(1);
});

test("interrupted run resumed externally is detected without reload and resubscribes SSE", async ({
  page,
}) => {
  const { task_id: taskId, run_id: runId } = runStateHelper("interrupted");
  let streamRequests = 0;
  page.on("request", (request) => {
    if (request.url().includes("/events/stream")) {
      streamRequests += 1;
    }
  });
  await page.goto(`/app/tasks/${taskId}`);
  await expect(page.getByRole("button", { name: /恢复任务/ })).toBeVisible();
  await page.evaluate(() => {
    (window as unknown as { __noReloadMarker?: string }).__noReloadMarker = "kept";
  });

  const response = await page.request.post(`/api/runs/${runId}/resume`);
  expect(response.ok()).toBeTruthy();
  await expect(page.getByRole("button", { name: "批准并执行" })).toBeVisible({
    timeout: 20_000,
  });
  await expect.poll(() => streamRequests, { timeout: 15_000 }).toBeGreaterThan(0);
  const marker = await page.evaluate(
    () => (window as unknown as { __noReloadMarker?: string }).__noReloadMarker,
  );
  expect(marker).toBe("kept");

  await page.getByRole("button", { name: "批准并执行" }).click();
  await waitForSucceeded(page);
});
