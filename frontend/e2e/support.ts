import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, type Page } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const repoRoot = path.resolve(frontendRoot, "..");
export const backendRoot = path.join(repoRoot, "backend");
const benchmarkRoot = path.join(backendRoot, "benchmarks", "pydantic-v2");
const workDir = path.join(frontendRoot, "e2e", ".tmp");

export const paths = {
  repoRoot,
  source: path.join(benchmarkRoot, "source"),
  contract: path.join(benchmarkRoot, "acceptance", "test_sample_contract.py"),
  target: path.join(benchmarkRoot, "environments", "target"),
  workDir,
  workspaceRoot: path.join(workDir, "tasks"),
};

export interface TaskFormOverrides {
  title?: string;
  source?: string;
  acceptance?: string;
  workspaceRoot?: string;
  targetProject?: string;
}

export async function ensureModelConfigured(page: Page): Promise<void> {
  const response = await page.request.put("/api/settings/model", {
    data: {
      provider: "deepseek",
      base_url: "https://api.deepseek.com",
      model: "deepseek-flash",
      api_key: "sk-test-key",
      timeout_seconds: 120,
      max_retries: 3,
    },
  });
  expect(response.ok()).toBeTruthy();
}

export async function resetModelSettings(page: Page): Promise<void> {
  const response = await page.request.delete("/api/settings/model");
  expect(response.ok()).toBeTruthy();
}

export async function fillTaskForm(
  page: Page,
  overrides: TaskFormOverrides = {},
): Promise<void> {
  if (overrides.title !== undefined) {
    await page.getByLabel(/^任务标题/).fill(overrides.title);
  }
  await page.getByLabel(/^来源仓库路径/).fill(overrides.source ?? paths.source);
  await page.getByLabel(/^验收契约路径/).fill(overrides.acceptance ?? paths.contract);
  await page.getByLabel(/^工作区根目录/).fill(overrides.workspaceRoot ?? paths.workspaceRoot);
  await page.getByLabel(/^目标环境路径/).fill(overrides.targetProject ?? paths.target);
}

export async function openNewTaskPage(page: Page): Promise<void> {
  await page.goto("/app/tasks/new");
  await expect(page.getByLabel(/^来源仓库路径/)).toBeVisible();
}

export async function createDraftViaUi(
  page: Page,
  overrides: TaskFormOverrides = {},
): Promise<string> {
  await openNewTaskPage(page);
  await fillTaskForm(page, overrides);
  await page.getByRole("button", { name: "创建任务" }).click();
  await expect(page).toHaveURL(/\/app\/tasks\/[0-9a-f-]+$/);
  const url = new URL(page.url());
  return url.pathname.split("/").pop() ?? "";
}

export async function createDraftViaApi(
  page: Page,
  overrides: TaskFormOverrides = {},
): Promise<string> {
  const response = await page.request.post("/api/tasks/drafts", {
    data: {
      title: overrides.title ?? "E2E API 草稿",
      source: overrides.source ?? paths.source,
      acceptance: overrides.acceptance ?? paths.contract,
      workspace_root: overrides.workspaceRoot ?? paths.workspaceRoot,
      validation_mode: "host",
      target_project: overrides.targetProject ?? paths.target,
      timeout_seconds: 120,
      max_context_files: 5,
      max_context_bytes: 10000,
      budget: {
        max_model_calls: 12,
        max_tool_calls: 30,
        max_repair_rounds: 2,
        max_tokens: 200000,
        max_seconds: 600,
        max_execute_turns: 10,
        max_plan_attempts: 2,
        max_tool_failures: 4,
        max_context_chars: 120000,
      },
    },
  });
  expect(response.ok()).toBeTruthy();
  const body = (await response.json()) as { id: string };
  return body.id;
}

export async function startAndApprove(page: Page): Promise<void> {
  await page.getByRole("button", { name: "开始任务" }).click();
  const approve = page.getByRole("button", { name: "批准并执行" });
  await expect(approve).toBeVisible({ timeout: 30_000 });
  await approve.click();
}

export async function waitForSucceeded(page: Page): Promise<void> {
  await expect(page.getByText("任务已完成")).toBeVisible({ timeout: 60_000 });
}

export async function createAndCompleteTask(
  page: Page,
  title = "E2E 完成流程",
): Promise<{ taskId: string; runId: string }> {
  const taskId = await createDraftViaUi(page, { title });
  await page.getByRole("button", { name: "开始任务" }).click();
  const approve = page.getByRole("button", { name: "批准并执行" });
  await expect(approve).toBeVisible({ timeout: 30_000 });
  await approve.click();
  await waitForSucceeded(page);
  const runId = await latestRunId(page, taskId);
  return { taskId, runId };
}

export async function latestRunId(page: Page, taskId: string): Promise<string> {
  const response = await page.request.get(`/api/tasks/${taskId}`);
  expect(response.ok()).toBeTruthy();
  const body = (await response.json()) as { runs: { id: string }[] };
  expect(body.runs.length).toBeGreaterThan(0);
  return body.runs[body.runs.length - 1].id;
}

export async function waitForRunStatus(
  page: Page,
  runId: string,
  statuses: string[],
  timeoutMs = 60_000,
): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  let last = "";
  while (Date.now() < deadline) {
    const response = await page.request.get(`/api/runs/${runId}`);
    if (response.ok()) {
      const body = (await response.json()) as { run: { status: string } };
      last = body.run.status;
      if (statuses.includes(last)) {
        return last;
      }
    }
    await page.waitForTimeout(200);
  }
  throw new Error(`run ${runId} did not reach ${statuses.join("/")} (last=${last})`);
}

export function runStateHelper(state: "queued" | "interrupted" | "paused" | "budget_exhausted"): {
  task_id: string;
  run_id: string;
} {
  const output = execFileSync(
    "uv",
    [
      "run",
      "--locked",
      "python",
      "scripts/frontend_e2e_server.py",
      "create-run",
      "--work-dir",
      workDir,
      "--state",
      state,
    ],
    { cwd: backendRoot, encoding: "utf8" },
  );
  const line = output.trim().split(/\r?\n/).filter(Boolean).pop() ?? "{}";
  return JSON.parse(line) as { task_id: string; run_id: string };
}

export async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => {
    const docOverflow = document.documentElement.scrollWidth - window.innerWidth;
    const containers: string[] = [];
    for (const element of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
      if (element.closest(".monaco-diff-editor, pre")) {
        continue;
      }
      const style = getComputedStyle(element);
      if (style.overflowX !== "auto" && style.overflowX !== "scroll") {
        continue;
      }
      if (element.clientWidth === 0 || element.scrollWidth <= element.clientWidth + 1) {
        continue;
      }
      const className = (element.getAttribute("class") ?? "").slice(0, 80);
      containers.push(
        `${element.tagName.toLowerCase()}.${className} (${element.scrollWidth}>${element.clientWidth})`,
      );
    }
    return { docOverflow, containers };
  });
  expect(overflow.docOverflow).toBeLessThanOrEqual(1);
  expect(overflow.containers).toEqual([]);
}
