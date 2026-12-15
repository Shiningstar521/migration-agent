import { expect, test } from "@playwright/test";

import { createTaskViaUi, waitForStatus } from "./support";

test("reloads at confirmation and backfills events after an SSE drop", async ({ page }) => {
  const sseRequests: Array<{ url: string; lastEventId: string | null }> = [];
  let dropped = false;
  await page.route("**/api/runs/*/events/stream*", async (route) => {
    const request = route.request();
    sseRequests.push({
      url: request.url(),
      lastEventId: request.headers()["last-event-id"] ?? null,
    });
    if (!dropped) {
      dropped = true;
      await route.abort("failed");
      return;
    }
    await route.continue();
  });

  await createTaskViaUi(page);
  await waitForStatus(page, "等待确认");
  await page.reload();
  await waitForStatus(page, "等待确认");
  await expect(page.locator(".plan-card__summary")).toContainText(
    "Migrate the sample",
  );

  await page.getByRole("button", { name: "批准并执行" }).click();
  await waitForStatus(page, "成功");

  expect(sseRequests.length).toBeGreaterThanOrEqual(2);
  const ids = await page
    .locator('[data-testid="event-item"]')
    .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-event-id")));
  expect(ids.length).toBeGreaterThan(0);
  expect(new Set(ids).size).toBe(ids.length);
  expect(sseRequests.some((item) => item.lastEventId !== null)).toBe(true);
});
