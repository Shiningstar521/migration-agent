import { expect, test } from "@playwright/test";

import {
  createAndCompleteTask,
  createDraftViaApi,
  createDraftViaUi,
  ensureModelConfigured,
  expectNoHorizontalOverflow,
  resetModelSettings,
  runStateHelper,
  startAndApprove,
  waitForSucceeded,
} from "./support";

test.beforeEach(async ({ page }) => {
  await ensureModelConfigured(page);
});

test("flow 1: unconfigured banner, model settings save, and banner clears without reload", async ({
  page,
}) => {
  await resetModelSettings(page);
  await page.goto("/app/tasks/new");
  await expect(page.getByText("尚未配置模型，请先完成模型设置后再创建任务。")).toBeVisible();
  await expect(page.getByRole("button", { name: /创建任务/ })).toBeDisabled();

  await page.getByRole("button", { name: /去设置模型/ }).click();
  await expect(page).toHaveURL(/\/app\/settings\/model$/);
  await expect(page.getByText(/API Key 以明文保存在本机数据库/)).toBeVisible();

  await page.getByLabel(/^供应商预设/).selectOption("openai");
  await expect(page.getByLabel(/^模型名称/)).toHaveValue("gpt-4o-mini");
  await expect(page.getByLabel(/^Base URL/)).toHaveValue("https://api.openai.com/v1");
  await page.getByLabel(/^API Key/).fill("sk-test-key");
  await page.getByRole("button", { name: /保存设置/ }).click();
  await expect(page.getByText("已保存，新任务与对话立即生效。")).toBeVisible();
  await expect(page.getByText("已配置", { exact: true }).first()).toBeVisible();

  const saved = await (await page.request.get("/api/settings/model")).json();
  expect(saved.provider).toBe("openai");
  expect(saved.base_url).toBe("https://api.openai.com/v1");

  await page.getByRole("button", { name: "新建任务" }).click();
  await expect(page).toHaveURL(/\/app\/tasks\/new$/);
  await expect(page.getByText("尚未配置模型，请先完成模型设置后再创建任务。")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /创建任务/ })).toBeEnabled();
});

test("flow 2: landing page has no settings request and enters the workspace", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /把依赖升级交给/ })).toBeVisible();
  expect(requests.some((url) => url.includes("/settings/model"))).toBe(false);

  await page.getByRole("button", { name: /开始体验/ }).click();
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("heading", { name: "开始一个新任务" })).toBeVisible();
  await page.getByRole("button", { name: /新建迁移任务/ }).click();
  await expect(page).toHaveURL(/\/app\/tasks\/new$/);

  await page.goto("/app");
  await page.getByRole("button", { name: "新建任务" }).click();
  await expect(page).toHaveURL(/\/app\/tasks\/new$/);
  expect(requests.some((url) => /(?:\/monaco\.ts(?:\?|$)|monaco-editor)/.test(url))).toBe(false);
});

test("flow 3: draft lifecycle, sidebar edit/delete, centered empty state, start/approve/success", async ({
  page,
}) => {
  const firstId = await createDraftViaUi(page, { title: "E2E 草稿一" });
  await expect(page.getByText("这个任务要做什么？")).toBeVisible();
  await expect(page.getByRole("button", { name: "当前模型与切换" })).toContainText(
    "deepseek-flash",
  );
  const detail = await (await page.request.get(`/api/tasks/${firstId}`)).json();
  expect(detail.runs).toHaveLength(0);

  const secondId = await createDraftViaUi(page, { title: "E2E 草稿二" });
  await expect(page).toHaveURL(new RegExp(`/app/tasks/${secondId}$`));
  await expect(page.getByTestId(`sidebar-task-${firstId}`)).toBeVisible();

  await page.getByTestId(`sidebar-task-${firstId}`).getByRole("button", { name: "任务操作" }).click();
  await page.getByRole("menuitem", { name: /编辑/ }).click();
  await expect(page).toHaveURL(new RegExp(`/app/tasks/${firstId}/edit$`));
  await page.getByLabel(/^任务标题/).fill("E2E 已编辑草稿");
  await page.getByRole("button", { name: "保存修改" }).click();
  await expect(page).toHaveURL(new RegExp(`/app/tasks/${firstId}$`));
  await expect(page.getByRole("heading", { name: "E2E 已编辑草稿" })).toBeVisible();

  await page.getByTestId(`sidebar-task-${secondId}`).getByRole("button", { name: "任务操作" }).click();
  await page.getByRole("menuitem", { name: /删除/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "删除" }).click();
  await expect(page.getByTestId(`sidebar-task-${secondId}`)).toHaveCount(0);

  await expect(page.getByText("这个任务要做什么？")).toBeVisible();
  await startAndApprove(page);
  await waitForSucceeded(page);
});

test("flow 4: pause a running run and resume to success", async ({ page }) => {
  const taskId = await createDraftViaApi(page, { title: "E2E 暂停继续" });
  await page.goto(`/app/tasks/${taskId}`);
  await page.getByRole("button", { name: "开始任务" }).click();
  const approve = page.getByRole("button", { name: "批准并执行" });
  await expect(approve).toBeVisible({ timeout: 30_000 });
  await approve.click();

  const pause = page.getByRole("button", { name: /暂停任务/ });
  await expect(pause).toBeVisible({ timeout: 30_000 });
  await pause.click();
  await expect(page.getByRole("heading", { name: "任务已暂停" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("任务暂停中").first()).toBeVisible();

  await page.getByRole("button", { name: /继续任务/ }).first().click();
  await waitForSucceeded(page);
});

test("flow 5: interrupted run shows 恢复任务 and resumes to success", async ({ page }) => {
  const { task_id: taskId } = runStateHelper("interrupted");
  await page.goto(`/app/tasks/${taskId}`);
  const resume = page.getByRole("button", { name: /恢复任务/ });
  await expect(resume).toBeVisible();
  await resume.click();
  const approve = page.getByRole("button", { name: "批准并执行" });
  await expect(approve).toBeVisible({ timeout: 30_000 });
  await approve.click();
  await waitForSucceeded(page);
});

test("flow 6: review overlay, Monaco diff, collapse toggle, export and full review page", async ({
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
  const { taskId, runId } = await createAndCompleteTask(page, "E2E 审查导出");
  await page.getByRole("button", { name: /查看结果审查/ }).first().click();
  await expect(page).toHaveURL(new RegExp(`review=1`));
  await expect(page.getByRole("button", { name: "关闭结果审查" })).toBeVisible();
  await expect(page.locator(".monaco-diff-editor")).toBeVisible({ timeout: 30_000 });

  const collapse = page.getByRole("button", { name: /折叠未更改区域/ });
  await collapse.click();
  await expect(page.getByRole("button", { name: /展开全部区域/ })).toBeVisible();

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: /导出补丁/ }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("agent.diff");

  await page.getByRole("button", { name: "关闭结果审查" }).click();
  await expect(page).not.toHaveURL(/review=1/);

  await page.goto(`/app/tasks/${taskId}/review?run=${runId}`);
  await expect(page).toHaveURL(new RegExp(`/review\\?run=${runId}$`));
  await expect(page.getByRole("button", { name: "返回任务" })).toBeVisible();
  await expect(page.getByText("sample_app/models.py").first()).toBeVisible();
  await page.getByRole("button", { name: "返回任务" }).click();
  await expect(page).toHaveURL(new RegExp(`/app/tasks/${taskId}\\?run=${runId}$`));
  expect(consoleErrors).toEqual([]);
  expect(badResponses).toEqual([]);
});

test("flow 7: chat streams a scripted answer and persists across reload", async ({ page }) => {
  const { task_id: taskId } = runStateHelper("paused");
  await page.goto(`/app/tasks/${taskId}`);
  const input = page.getByPlaceholder(/问问 Agent/);
  await expect(input).toBeVisible();
  await input.fill("平台怎么用？");
  await input.press("Enter");
  await expect(page.getByText(/使用流程/).last()).toBeVisible({ timeout: 30_000 });
  await page.reload();
  await expect(page.getByText(/使用流程/).last()).toBeVisible({ timeout: 15_000 });
});

test("flow 8: budget exhaustion failure offers prefilled retry with increased budget", async ({
  page,
}) => {
  const { task_id: taskId } = runStateHelper("budget_exhausted");
  await page.goto(`/app/tasks/${taskId}`);
  await expect(page.getByText("任务已停止 · 预算耗尽")).toBeVisible();
  await page.getByRole("button", { name: /提高预算并重试/ }).click();
  await expect(page).toHaveURL(
    new RegExp(`/app/tasks/new\\?from=${taskId}&retryReason=model_call_limit$`),
  );
  await expect(
    page.getByText("已将「模型调用上限」从 12 提高到 18，可继续手动调整后提交。"),
  ).toBeVisible();
  const modelCalls = page.getByLabel("模型调用上限");
  await expect(modelCalls).toHaveValue("18");
  await page.getByRole("button", { name: /创建任务/ }).click();
  await expect(page).toHaveURL(/\/app\/tasks\/[0-9a-f-]+$/);
  const newTaskId = new URL(page.url()).pathname.split("/").pop() ?? "";
  expect(newTaskId).not.toBe(taskId);
  const created = await (await page.request.get(`/api/tasks/${newTaskId}`)).json();
  expect(created.task.budget.max_model_calls).toBe(18);
});

test("flow 9: composer model badge quick switch updates model and base_url", async ({ page }) => {
  const taskId = await createDraftViaApi(page, { title: "E2E 模型切换" });
  await page.goto(`/app/tasks/${taskId}`);
  const badge = page.getByRole("button", { name: "当前模型与切换" });
  await expect(badge).toContainText("deepseek-flash");
  await badge.click();
  await page.getByRole("menuitem", { name: /gpt-4o-mini/ }).click();
  await expect(page.getByRole("button", { name: "当前模型与切换" })).toContainText("gpt-4o-mini");
  const settings = await (await page.request.get("/api/settings/model")).json();
  expect(settings.model).toBe("gpt-4o-mini");
  expect(settings.provider).toBe("openai");
  expect(settings.base_url).toBe("https://api.openai.com/v1");
});

test("flow 10: narrow-screen drawers, event drawer, full review and no horizontal overflow", async ({
  page,
}) => {
  const { taskId, runId } = await createAndCompleteTask(page, "E2E 窄屏");
  await page.setViewportSize({ width: 768, height: 900 });

  await page.goto("/app");
  await expect(page.getByRole("button", { name: "打开任务列表" })).toBeVisible();
  await page.getByRole("button", { name: "打开任务列表" }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await drawer.getByRole("button", { name: "新建任务" }).click();
  await expect(page).toHaveURL(/\/app\/tasks\/new$/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expectNoHorizontalOverflow(page);

  await page.getByRole("button", { name: "打开任务列表" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByTestId(`sidebar-task-${taskId}`).locator("a").click();
  await expect(page).toHaveURL(new RegExp(`/app/tasks/${taskId}$`));
  await expect(page.getByRole("dialog")).toHaveCount(0);

  await page.goto("/app/settings/model");
  await page.getByRole("button", { name: "打开任务列表" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "关闭侧边栏" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expectNoHorizontalOverflow(page);

  const paused = runStateHelper("paused");
  await page.goto(`/app/tasks/${paused.task_id}`);
  await page.getByRole("button", { name: /执行事件/ }).click();
  const eventDrawer = page.getByRole("dialog");
  await expect(eventDrawer).toBeVisible();
  await expect(eventDrawer.getByText("任务暂停中").first()).toBeVisible();
  await page.getByRole("button", { name: "关闭执行事件" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expectNoHorizontalOverflow(page);

  await page.goto(`/app/tasks/${taskId}?run=${runId}`);
  await page.getByRole("button", { name: /查看结果审查/ }).click();
  await expect(page).toHaveURL(new RegExp(`/app/tasks/${taskId}/review\\?run=${runId}$`));
  await expect(page.getByRole("button", { name: "返回任务" })).toBeVisible();
  await expectNoHorizontalOverflow(page);
});

test("flow 10b: core pages have no horizontal overflow at 375/768/1024/1280/1440", async ({
  page,
}) => {
  const taskId = await createDraftViaApi(page, { title: "E2E 响应式" });
  for (const width of [375, 768, 1024, 1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/app");
    await expectNoHorizontalOverflow(page);
    await page.goto("/app/tasks/new");
    await expect(page.getByLabel(/^来源仓库路径/)).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await page.goto("/app/settings/model");
    await expect(page.getByText("生效范围")).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await page.goto(`/app/tasks/${taskId}`);
    await expect(page.getByText("这个任务要做什么？")).toBeVisible();
    await expectNoHorizontalOverflow(page);
  }
});

test("flow 11: legacy routes redirect and preserve query parameters", async ({ page }) => {
  const taskId = await createDraftViaApi(page, { title: "E2E 旧路由" });
  await page.goto("/tasks");
  await expect(page).toHaveURL(/\/app$/);
  await page.goto(`/tasks/new?from=${taskId}&retryReason=token_limit`);
  await expect(page).toHaveURL(
    new RegExp(`/app/tasks/new\\?from=${taskId}&retryReason=token_limit$`),
  );
  await expect(
    page.getByText("已将「Token 预算」从 200000 提高到 300000，可继续手动调整后提交。"),
  ).toBeVisible();
  await page.goto(`/tasks/${taskId}`);
  await expect(page).toHaveURL(new RegExp(`/app/tasks/${taskId}$`));
  const data = await (await page.request.get(`/api/tasks/${taskId}`)).json();
  expect(data.runs).toHaveLength(0);
});

test("flow 12: sidebar and event panel collapse state persists across reloads", async ({ page }) => {
  const { task_id: taskId } = runStateHelper("paused");
  await page.goto("/app");
  await page.getByRole("button", { name: "折叠侧边栏" }).click();
  await expect(page.getByRole("button", { name: "展开侧边栏" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "展开侧边栏" })).toBeVisible();
  await page.getByRole("button", { name: "展开侧边栏" }).click();
  await expect(page.getByRole("button", { name: "折叠侧边栏" })).toBeVisible();

  await page.goto(`/app/tasks/${taskId}`);
  await page.getByRole("button", { name: "折叠执行事件" }).click();
  await expect(page.getByRole("button", { name: "展开执行事件" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "展开执行事件" })).toBeVisible();
  await page.getByRole("button", { name: "展开执行事件" }).click();
  await expect(page.getByRole("button", { name: "折叠执行事件" })).toBeVisible();
});
