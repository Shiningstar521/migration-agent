import type {
  ModelSettings,
  ReviewSummaryResponse,
  RunListItem,
  TaskModel,
  TaskWorkspaceData,
} from "../../src/api/types";
import { mapRun, mapTask } from "../../src/api/mappers";

export const DEFAULT_BUDGET = {
  max_model_calls: 12,
  max_tool_calls: 30,
  max_repair_rounds: 2,
  max_tokens: 200_000,
  max_seconds: 600,
  max_execute_turns: 10,
  max_plan_attempts: 2,
  max_tool_failures: 4,
  max_context_chars: 120_000,
  max_repeated_calls: 3,
};

export function modelSettingsResponse(
  overrides: Partial<ModelSettings> = {},
): ModelSettings {
  return {
    configured: true,
    source: "settings",
    provider: "deepseek",
    baseUrl: "https://api.deepseek.com",
    model: "deepseek-flash",
    apiKeyHint: "sk-…a1b2",
    timeoutSeconds: 120,
    maxRetries: 3,
    updatedAt: "2026-01-01T00:00:00+00:00",
    ...overrides,
  };
}

export function taskModel(overrides: Partial<TaskModel> = {}): TaskModel {
  return {
    id: "t1",
    status: "pending",
    title: "pydantic-demo 迁移",
    description: null,
    source_path: "/home/demo/projects/pydantic-demo",
    source_commit: null,
    acceptance_path: "/home/demo/contracts/test_contract.py",
    target_project: "/home/demo/target",
    validation_mode: "host",
    image: "migration-agent-runner:py312",
    workspace_root: "work/agent-tasks",
    scope_include: [],
    scope_exclude: [],
    core_files: [],
    budget: { ...DEFAULT_BUDGET },
    run_config: {
      schema_version: 1,
      timeout_seconds: 300,
      max_context_files: 12,
      max_context_bytes: 40000,
      model_name: null,
    },
    created_at: "2026-01-01T00:00:00+00:00",
    updated_at: "2026-01-01T00:05:00+00:00",
    ...overrides,
  };
}

export function runItem(overrides: Partial<RunListItem> = {}): RunListItem {
  return {
    id: "r1",
    task_id: "t1",
    attempt: 1,
    status: "queued",
    thread_id: "thread-1",
    workspace_path: "/work/tasks/t1/repo",
    start_checkpoint: null,
    result_checkpoint: null,
    stop_reason: null,
    confirmation: null,
    confirmed_at: null,
    plan: null,
    usage: null,
    recovery_attempts: 0,
    recovery_not_before: null,
    pause_requested: false,
    source_unchanged: null,
    error_code: null,
    error_message: null,
    created_at: "2026-01-01T00:01:00+00:00",
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

/** View data exactly as endpoints.getTask() returns it (after mapping). */
export function taskResponse(
  task: Partial<TaskModel> = {},
  runs: Partial<RunListItem>[] = [],
): TaskWorkspaceData {
  return {
    task: mapTask(taskModel(task)),
    runs: runs.map((run) => mapRun(runItem({ task_id: task.id ?? "t1", ...run }))),
  };
}

export const SAMPLE_PLAN = {
  summary: "将所有模型迁移到 Pydantic V2",
  files: ["sample_app/models.py"],
  steps: ["替换 validator 为 field_validator"],
  validation: "运行独立验收契约",
  risks: [],
};

export function reviewSummary(
  overrides: Partial<ReviewSummaryResponse> = {},
): ReviewSummaryResponse {
  return {
    run_id: "r1",
    task_id: "t1",
    status: "succeeded",
    stop_reason: "validation_passed",
    error_code: null,
    error_message: null,
    source_unchanged: true,
    finished_at: "2026-01-01T00:10:00+00:00",
    changed_files: [{ path: "sample_app/models.py", additions: 3, deletions: 1 }],
    total_additions: 3,
    total_deletions: 1,
    validation: { passed: true, returncode: 0, stdout: "2 passed", stderr: "" },
    usage: { model_calls: 3, tool_calls: 4, total_tokens: 1500, limits: { max_model_calls: 12, max_tokens: 200000 } },
    artifacts: [
      {
        kind: "diff",
        relative_path: "artifacts/agent.diff",
        sha256: "9f2c41a7b3e8",
        byte_count: 2486,
      },
    ],
    ...overrides,
  };
}

export function mockMatchMedia(matches: boolean) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => ({
      matches,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
}
