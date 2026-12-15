import type {
  BudgetRequest,
  TaskCreateRequest,
  TaskResponse,
} from "../api/types";

export interface TaskFormValues {
  source: string;
  acceptance: string;
  workspace_root: string;
  validation_mode: "host" | "docker";
  target_project?: string;
  image: string;
  timeout_seconds: number;
  model_name?: string;
  source_commit?: string;
  budget: BudgetRequest;
  max_context_files: number;
  max_context_bytes: number;
  scope_include?: string;
  scope_exclude?: string;
  core_files?: string;
}

export const DEFAULT_BUDGET: BudgetRequest = {
  max_model_calls: 12,
  max_tool_calls: 30,
  max_repair_rounds: 2,
  max_tokens: 200_000,
  max_seconds: 600,
  max_execute_turns: 10,
  max_plan_attempts: 2,
  max_tool_failures: 4,
  max_context_chars: 120_000,
};

export const DEFAULT_TASK_FORM: TaskFormValues = {
  source: "",
  acceptance: "",
  workspace_root: "work/agent-tasks",
  validation_mode: "host",
  target_project: "",
  image: "migration-agent-runner:py312",
  timeout_seconds: 300,
  model_name: "",
  source_commit: "",
  budget: DEFAULT_BUDGET,
  max_context_files: 12,
  max_context_bytes: 40_000,
  scope_include: "",
  scope_exclude: "",
  core_files: "",
};

function asNumber(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function asText(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

export function parseLines(value: string | undefined): string[] {
  if (!value) {
    return [];
  }
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

export function formValuesFromTask(response: TaskResponse): TaskFormValues {
  const { task } = response;
  const budgetSource = task.budget ?? {};
  const config = task.run_config ?? {};
  return {
    source: task.source_path,
    acceptance: task.acceptance_path,
    workspace_root: task.workspace_root,
    validation_mode: task.validation_mode === "docker" ? "docker" : "host",
    target_project: task.target_project ?? "",
    image: task.image ?? DEFAULT_TASK_FORM.image,
    timeout_seconds: asNumber(config.timeout_seconds, DEFAULT_TASK_FORM.timeout_seconds),
    model_name: asText(config.model_name),
    source_commit: task.source_commit ?? "",
    budget: {
      max_model_calls: asNumber(
        budgetSource.max_model_calls,
        DEFAULT_BUDGET.max_model_calls,
      ),
      max_tool_calls: asNumber(budgetSource.max_tool_calls, DEFAULT_BUDGET.max_tool_calls),
      max_repair_rounds: asNumber(
        budgetSource.max_repair_rounds,
        DEFAULT_BUDGET.max_repair_rounds,
      ),
      max_tokens: asNumber(budgetSource.max_tokens, DEFAULT_BUDGET.max_tokens),
      max_seconds: asNumber(budgetSource.max_seconds, DEFAULT_BUDGET.max_seconds),
      max_execute_turns: asNumber(
        budgetSource.max_execute_turns,
        DEFAULT_BUDGET.max_execute_turns,
      ),
      max_plan_attempts: asNumber(
        budgetSource.max_plan_attempts,
        DEFAULT_BUDGET.max_plan_attempts,
      ),
      max_tool_failures: asNumber(
        budgetSource.max_tool_failures,
        DEFAULT_BUDGET.max_tool_failures,
      ),
      max_context_chars: asNumber(
        budgetSource.max_context_chars,
        DEFAULT_BUDGET.max_context_chars,
      ),
    },
    max_context_files: asNumber(
      config.max_context_files,
      DEFAULT_TASK_FORM.max_context_files,
    ),
    max_context_bytes: asNumber(
      config.max_context_bytes,
      DEFAULT_TASK_FORM.max_context_bytes,
    ),
    scope_include: task.scope_include.join("\n"),
    scope_exclude: task.scope_exclude.join("\n"),
    core_files: task.core_files.join("\n"),
  };
}

export function toTaskCreateRequest(values: TaskFormValues): TaskCreateRequest {
  const source = asText(values.source).trim();
  const budget = values.budget ?? DEFAULT_BUDGET;
  const text = (value: unknown, fallback = "") => asText(value, fallback);
  return {
    source,
    acceptance: text(values.acceptance).trim(),
    workspace_root:
      text(values.workspace_root).trim() || DEFAULT_TASK_FORM.workspace_root,
    validation_mode: values.validation_mode === "docker" ? "docker" : "host",
    target_project: text(values.target_project).trim() || null,
    image: text(values.image).trim() || DEFAULT_TASK_FORM.image,
    timeout_seconds: asNumber(values.timeout_seconds, DEFAULT_TASK_FORM.timeout_seconds),
    budget: {
      max_model_calls: asNumber(budget.max_model_calls, DEFAULT_BUDGET.max_model_calls),
      max_tool_calls: asNumber(budget.max_tool_calls, DEFAULT_BUDGET.max_tool_calls),
      max_repair_rounds: asNumber(
        budget.max_repair_rounds,
        DEFAULT_BUDGET.max_repair_rounds,
      ),
      max_tokens: asNumber(budget.max_tokens, DEFAULT_BUDGET.max_tokens),
      max_seconds: asNumber(budget.max_seconds, DEFAULT_BUDGET.max_seconds),
      max_execute_turns: asNumber(
        budget.max_execute_turns,
        DEFAULT_BUDGET.max_execute_turns,
      ),
      max_plan_attempts: asNumber(
        budget.max_plan_attempts,
        DEFAULT_BUDGET.max_plan_attempts,
      ),
      max_tool_failures: asNumber(
        budget.max_tool_failures,
        DEFAULT_BUDGET.max_tool_failures,
      ),
      max_context_chars: asNumber(
        budget.max_context_chars,
        DEFAULT_BUDGET.max_context_chars,
      ),
    },
    max_context_files: asNumber(
      values.max_context_files,
      DEFAULT_TASK_FORM.max_context_files,
    ),
    max_context_bytes: asNumber(
      values.max_context_bytes,
      DEFAULT_TASK_FORM.max_context_bytes,
    ),
    model_name: text(values.model_name).trim() || null,
    source_commit: text(values.source_commit).trim() || null,
    scope_include: parseLines(text(values.scope_include)),
    scope_exclude: parseLines(text(values.scope_exclude)),
    core_files: parseLines(text(values.core_files)),
  };
}
