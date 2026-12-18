import type { Budget, DraftPayload, Task } from "../api/types";

// Default matches the "high" preset: evaluation showed a real repository needs
// ~25 model calls and 25 repair rounds to succeed. -1 means unlimited.
export const DEFAULT_BUDGET: Budget = {
  max_model_calls: 40,
  max_tool_calls: 80,
  max_repair_rounds: 25,
  max_tokens: 1_300_000,
  max_seconds: 900,
  max_execute_turns: 25,
  max_plan_attempts: 2,
  max_tool_failures: 8,
  max_context_chars: 120_000,
  max_repeated_calls: 3,
};

export interface TaskFormValues {
  title: string;
  description: string;
  source: string;
  acceptance: string;
  workspaceRoot: string;
  validationMode: "host" | "docker";
  targetProject: string;
  image: string;
  timeoutSeconds: string;
  modelName: string;
  sourceCommit: string;
  maxContextFiles: string;
  maxContextBytes: string;
  scopeInclude: string;
  scopeExclude: string;
  coreFiles: string;
  budget: Budget;
}

export function emptyTaskForm(): TaskFormValues {
  return {
    title: "",
    description: "",
    source: "",
    acceptance: "",
    workspaceRoot: "work/agent-tasks",
    validationMode: "host",
    targetProject: "",
    image: "migration-agent-runner:py312",
    timeoutSeconds: "300",
    modelName: "",
    sourceCommit: "",
    maxContextFiles: "12",
    maxContextBytes: "40000",
    scopeInclude: "",
    scopeExclude: "",
    coreFiles: "",
    budget: { ...DEFAULT_BUDGET },
  };
}

export function taskFormFromTask(task: Task): TaskFormValues {
  const form = emptyTaskForm();
  form.title = task.title;
  form.description = task.description ?? "";
  form.source = task.source;
  form.acceptance = task.acceptance;
  form.workspaceRoot = task.workspaceRoot;
  form.validationMode = task.validationMode;
  form.targetProject = task.targetProject ?? "";
  form.image = task.image ?? form.image;
  form.timeoutSeconds = String(task.timeoutSeconds ?? 300);
  form.modelName = task.modelName ?? "";
  form.sourceCommit = task.sourceCommit ?? "";
  form.maxContextFiles = String(task.maxContextFiles ?? 12);
  form.maxContextBytes = String(task.maxContextBytes ?? 40_000);
  form.scopeInclude = task.scopeInclude.join("\n");
  form.scopeExclude = task.scopeExclude.join("\n");
  form.coreFiles = task.coreFiles.join("\n");
  form.budget = { ...DEFAULT_BUDGET, ...task.budget };
  return form;
}

function splitLines(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

function positiveNumber(value: string, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function minInteger(value: string, fallback: number, minimum: number): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.max(minimum, Math.trunc(parsed));
}

/** Map the form to the snake_case draft create/PATCH payload. */
export function draftPayloadFromForm(form: TaskFormValues): DraftPayload {
  return {
    title: form.title.trim(),
    description: form.description.trim(),
    source: form.source.trim(),
    acceptance: form.acceptance.trim(),
    workspace_root: form.workspaceRoot.trim() || "work/agent-tasks",
    validation_mode: form.validationMode,
    target_project: form.targetProject.trim() || null,
    image: form.image.trim() || "migration-agent-runner:py312",
    timeout_seconds: positiveNumber(form.timeoutSeconds, 300),
    budget: { ...form.budget },
    max_context_files: minInteger(form.maxContextFiles, 12, 1),
    max_context_bytes: minInteger(form.maxContextBytes, 40_000, 1),
    model_name: form.modelName.trim() || null,
    scope_include: splitLines(form.scopeInclude),
    scope_exclude: splitLines(form.scopeExclude),
    core_files: splitLines(form.coreFiles),
    source_commit: form.sourceCommit.trim() || null,
  };
}

/** Client-side numeric bounds mirroring backend BudgetRequest/TaskCreateRequest. */
export function validateTaskFormNumbers(form: TaskFormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  const timeout = Number(form.timeoutSeconds);
  if (!Number.isFinite(timeout) || timeout <= 0 || timeout > 7200) {
    errors.timeoutSeconds = "超时秒数需在 1–7200 之间";
  }
  const files = Number(form.maxContextFiles);
  if (!Number.isInteger(files) || files < 1 || files > 100) {
    errors.maxContextFiles = "上下文文件上限需为 1–100 的整数";
  }
  const bytes = Number(form.maxContextBytes);
  if (!Number.isInteger(bytes) || bytes < 1 || bytes > 1_000_000) {
    errors.maxContextBytes = "上下文字节上限需为 1–1000000 的整数";
  }
  const budget = form.budget;
  const integerRules: [keyof Budget, number, number, string][] = [
    ["max_model_calls", -1, 1000, "模型调用上限需为 -1（不限）或 0–1000 的整数"],
    ["max_tool_calls", -1, 5000, "工具调用上限需为 -1（不限）或 0–5000 的整数"],
    ["max_repair_rounds", -1, 50, "修复轮数上限需为 -1（不限）或 0–50 的整数"],
    ["max_tokens", -1, 20_000_000, "Token 预算需为 -1（不限）或 0–20000000 的整数"],
    ["max_execute_turns", 1, 1000, "执行轮数上限需为 1–1000 的整数"],
    ["max_plan_attempts", 1, 100, "计划尝试上限需为 1–100 的整数"],
    ["max_tool_failures", 1, 100, "工具失败上限需为 1–100 的整数"],
    ["max_context_chars", 1000, 5_000_000, "上下文字符上限需为 1000–5000000 的整数"],
  ];
  for (const [key, min, max, message] of integerRules) {
    const value = budget[key];
    if (!Number.isInteger(value) || value < min || value > max) {
      errors[`budget.${key}`] = message;
    }
  }
  if (!Number.isFinite(budget.max_seconds) || budget.max_seconds <= 0 || budget.max_seconds > 7200) {
    errors["budget.max_seconds"] = "时间上限需在 1–7200 秒之间";
  }
  return errors;
}

export { splitLines };
