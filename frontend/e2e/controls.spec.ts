import { expect, test } from "@playwright/test";

import {
  createTaskViaUi,
  fillTaskForm,
  paths,
  runStateHelper,
  waitForStatus,
} from "./support";

test("cancels a queued run through the confirmation modal", async ({ page }) => {
  const ref = runStateHelper("queued");
  await page.goto(`/tasks/${ref.task_id}`);
  await waitForStatus(page, "排队中");

  await page.getByRole("button", { name: "取消任务" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "确认取消" }).click();
  await waitForStatus(page, "已取消");
});

test("resumes an interrupted run and completes after approval", async ({ page }) => {
  const ref = runStateHelper("interrupted");
  await page.goto(`/tasks/${ref.task_id}`);
  await waitForStatus(page, "已中断");

  await page.getByRole("button", { name: "恢复运行" }).click();
  await waitForStatus(page, "等待确认");
  await expect(page.locator(".plan-card__summary")).toContainText("Migrate the sample");
  await page.getByRole("button", { name: "批准并执行" }).click();
  await waitForStatus(page, "成功");
});

test("shows a 422 path error and stays on the create page", async ({ page }) => {
  await page.goto("/tasks/new");
  await fillTaskForm(page, { source: `${paths.repoRoot}/README.md` });
  await page.getByRole("button", { name: "提交迁移任务" }).click();

  await expect(page.getByText(/outside the allowed roots/)).toBeVisible();
  await expect(page).toHaveURL(/\/tasks\/new$/);
});

test("shows a failed run and prefills a new task from it", async ({ page }) => {
  await page.goto("/tasks/new");
  await fillTaskForm(page);
  await page.getByText(/高级配置/).click();
  await page.getByLabel("模型调用上限").fill("0");
  await page.getByRole("button", { name: "提交迁移任务" }).click();

  await expect(page).toHaveURL(/\/tasks\/[0-9a-f-]+$/);
  await waitForStatus(page, "失败");
  await expect(page.locator(".run-failure")).toContainText("budget_exhausted");
  await page.getByRole("link", { name: "新建任务（预填当前配置）" }).click();
  await expect(page).toHaveURL(/\/tasks\/new\?from=/);
  await expect(page.getByLabel("来源仓库路径")).toHaveValue(paths.source);
});

test("sends only one confirmation request while the action is busy", async ({
  page,
}) => {
  let confirmRequests = 0;
  await page.route("**/api/runs/*/confirm", async (route) => {
    confirmRequests += 1;
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.continue();
  });

  await createTaskViaUi(page);
  await waitForStatus(page, "等待确认");
  const approve = page.getByRole("button", { name: "批准并执行" });
  await approve.click();
  await expect(approve).toBeDisabled();
  await page.evaluate(() => {
    const buttons = Array.from(document.querySelectorAll("button"));
    const target = buttons.find((button) =>
      button.textContent?.includes("批准并执行"),
    ) as HTMLButtonElement | undefined;
    target?.click();
  });
  await waitForStatus(page, "成功");
  expect(confirmRequests).toBe(1);
});
