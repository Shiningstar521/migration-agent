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
  source?: string;
  acceptance?: string;
  workspaceRoot?: string;
  targetProject?: string;
}

export async function fillTaskForm(
  page: Page,
  overrides: TaskFormOverrides = {},
): Promise<void> {
  await page.getByLabel("来源仓库路径").fill(overrides.source ?? paths.source);
  await page
    .getByLabel("验收契约路径")
    .fill(overrides.acceptance ?? paths.contract);
  await page
    .getByLabel("工作区根目录")
    .fill(overrides.workspaceRoot ?? paths.workspaceRoot);
  await page
    .getByLabel("目标环境路径（可选）")
    .fill(overrides.targetProject ?? paths.target);
}

export async function createTaskViaUi(
  page: Page,
  overrides: TaskFormOverrides = {},
): Promise<void> {
  await page.goto("/tasks/new");
  await fillTaskForm(page, overrides);
  await page.getByRole("button", { name: "提交迁移任务" }).click();
  await expect(page).toHaveURL(/\/tasks\/[0-9a-f-]+$/);
}

export async function waitForStatus(page: Page, label: string): Promise<void> {
  await expect(page.getByTestId("run-status")).toContainText(label, {
    timeout: 30_000,
  });
}

export function runStateHelper(state: "queued" | "interrupted"): {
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
