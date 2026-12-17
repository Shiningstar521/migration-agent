import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

import {
  createAndCompleteTask,
  ensureModelConfigured,
  expectNoHorizontalOverflow,
} from "./support";

const screenshotDir = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../docs/改版说明/截图",
);
const capture = process.env.CAPTURE_SCREENSHOTS === "1";
const WIDTHS = [375, 768, 1024, 1280, 1440];

test.beforeEach(async ({ page }) => {
  await ensureModelConfigured(page);
});

async function snap(page: Page, name: string, width: number): Promise<void> {
  if (!capture) {
    return;
  }
  mkdirSync(screenshotDir, { recursive: true });
  await page.waitForTimeout(250);
  await page.screenshot({
    path: path.join(screenshotDir, `${name}-${width}.png`),
    animations: "disabled",
  });
}

test("visual acceptance at 375/768/1024/1280/1440 has no overflow or console errors", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  const badResponses: string[] = [];
  page.on("pageerror", (error) => consoleErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") {
      consoleErrors.push(message.text());
    }
  });
  page.on("response", (response) => {
    if (response.status() >= 400) {
      badResponses.push(`${response.status()} ${response.url()}`);
    }
  });

  const { taskId, runId } = await createAndCompleteTask(page, "E2E 视觉验收");
  await expect(page.getByText("任务已完成")).toBeVisible({ timeout: 60_000 });

  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 900 });

    await page.goto("/");
    await expect(page.getByRole("heading", { name: /把依赖升级交给/ })).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await snap(page, "landing", width);

    await page.goto("/app");
    await expect(page.getByRole("heading", { name: "开始一个新任务" })).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await snap(page, "welcome", width);

    await page.goto("/app/settings/model");
    await expect(page.getByText("生效范围")).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await snap(page, "model-settings", width);

    await page.goto("/app/tasks/new");
    await expect(page.getByLabel(/^来源仓库路径/)).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await snap(page, "task-create", width);

    await page.goto(`/app/tasks/${taskId}?run=${runId}`);
    await expect(page.getByText("任务已完成")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("验收通过").first()).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await snap(page, "task-workspace", width);

    await page.goto(`/app/tasks/${taskId}/review?run=${runId}`);
    await expect(page.locator(".monaco-diff-editor")).toBeVisible({ timeout: 30_000 });
    await expectNoHorizontalOverflow(page);
    await snap(page, "review", width);
  }

  expect(consoleErrors).toEqual([]);
  expect(badResponses).toEqual([]);
});

test("dark theme screenshots at 1280/1440 have no overflow or console errors", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("pageerror", (error) => consoleErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") {
      consoleErrors.push(message.text());
    }
  });

  const { taskId, runId } = await createAndCompleteTask(page, "E2E 深色主题验收");
  await page.evaluate(() => window.localStorage.setItem("ma.theme", "dark"));

  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });

    await page.goto("/");
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expectNoHorizontalOverflow(page);
    await snap(page, "landing-dark", width);

    await page.goto("/app");
    await expectNoHorizontalOverflow(page);
    await snap(page, "welcome-dark", width);

    await page.goto(`/app/tasks/${taskId}?run=${runId}`);
    await expect(page.getByText("任务已完成")).toBeVisible({ timeout: 30_000 });
    await expectNoHorizontalOverflow(page);
    await snap(page, "task-workspace-dark", width);

    await page.goto(`/app/tasks/${taskId}/review?run=${runId}`);
    await expect(page.locator(".monaco-diff-editor")).toBeVisible({ timeout: 30_000 });
    await expectNoHorizontalOverflow(page);
    await snap(page, "review-dark", width);
  }

  expect(consoleErrors).toEqual([]);
});
