import { expect, test } from "@playwright/test";

import { createDraftViaApi, ensureModelConfigured, latestRunId } from "./support";

test.beforeEach(async ({ page }) => {
  await ensureModelConfigured(page);
});

test("rejecting a plan ends the run as cancelled/plan_rejected", async ({ page }) => {
  const taskId = await createDraftViaApi(page, { title: "E2E 拒绝计划" });
  await page.goto(`/app/tasks/${taskId}`);
  await page.getByRole("button", { name: "开始任务" }).click();
  const reject = page.getByRole("button", { name: "拒绝计划" });
  await expect(reject).toBeVisible({ timeout: 30_000 });
  await reject.click();
  await expect(page.getByRole("heading", { name: "计划已拒绝" })).toBeVisible({ timeout: 30_000 });
  const runId = await latestRunId(page, taskId);
  const status = await (await page.request.get(`/api/runs/${runId}`)).json();
  expect(status.run.status).toBe("cancelled");
  expect(status.run.stop_reason).toBe("plan_rejected");
});

test("cancelling an awaiting-confirmation task stops it", async ({ page }) => {
  const taskId = await createDraftViaApi(page, { title: "E2E 取消任务" });
  await page.goto(`/app/tasks/${taskId}`);
  await page.getByRole("button", { name: "开始任务" }).click();
  await expect(page.getByRole("button", { name: "批准并执行" })).toBeVisible({
    timeout: 30_000,
  });
  await page.getByRole("button", { name: /取消任务/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "确认取消" }).click();
  await expect(page.getByRole("heading", { name: "任务已取消" })).toBeVisible({ timeout: 30_000 });
  const runId = await latestRunId(page, taskId);
  const status = await (await page.request.get(`/api/runs/${runId}`)).json();
  expect(status.run.status).toBe("cancelled");
});
