import { expect, test } from "@playwright/test";

import { createTaskViaUi, paths, waitForStatus } from "./support";

test("create, confirm, execute, review and export a migration", async ({ page }) => {
  await createTaskViaUi(page);
  await waitForStatus(page, "等待确认");
  await expect(page.locator(".plan-card__summary")).toContainText("Migrate the sample");

  await page.getByRole("button", { name: "批准并执行" }).click();
  await waitForStatus(page, "成功");
  await expect(page.getByText("plan_approved")).toBeVisible();
  await expect(page.getByText("run_finished")).toBeVisible();

  await page.reload();
  await waitForStatus(page, "成功");
  await page.getByRole("link", { name: /结果审查/ }).click();
  await expect(page.getByText("sample_app/models.py")).toBeVisible();
  await expect(page.locator(".monaco-diff-editor")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "展开全部区域" }).click();
  await expect(page.getByRole("button", { name: "折叠未更改区域" })).toBeVisible();
  await expect(page.getByTestId("validation-panel")).toContainText("通过");

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: /导出补丁/ }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("agent.diff");

  await page.goto("/tasks");
  await expect(page.getByText(paths.source).first()).toBeVisible();
});
