import type {
  Budget,
  ModelSettings,
  ModelSettingsResponse,
  Plan,
  Run,
  RunListItem,
  RunUsage,
  Task,
  TaskEvent,
  TaskListItem,
  TaskModel,
  TaskSummary,
} from "./types";
import { eventSummary } from "../lib/eventLabels";
import { DEFAULT_BUDGET } from "../lib/taskForm";

function num(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

export function mapBudget(raw: Record<string, unknown> | null | undefined): Budget {
  const source = raw ?? {};
  const merged = { ...DEFAULT_BUDGET } as Record<keyof Budget, number>;
  for (const key of Object.keys(DEFAULT_BUDGET) as (keyof Budget)[]) {
    merged[key] = num(source[key], DEFAULT_BUDGET[key]);
  }
  return merged as Budget;
}

export function mapTask(model: TaskModel): Task {
  const runConfig = model.run_config ?? {};
  return {
    id: model.id,
    title: model.title || model.id,
    description: model.description,
    status: model.status,
    updatedAt: model.updated_at ?? model.created_at ?? new Date().toISOString(),
    source: model.source_path,
    acceptance: model.acceptance_path,
    workspaceRoot: model.workspace_root,
    validationMode: model.validation_mode,
    targetProject: model.target_project,
    modelName: typeof runConfig.model_name === "string" ? runConfig.model_name : null,
    image: model.image,
    timeoutSeconds: num(runConfig.timeout_seconds, 300),
    maxContextFiles: num(runConfig.max_context_files, 12),
    maxContextBytes: num(runConfig.max_context_bytes, 40_000),
    sourceCommit: model.source_commit,
    scopeInclude: model.scope_include ?? [],
    scopeExclude: model.scope_exclude ?? [],
    coreFiles: model.core_files ?? [],
    budget: mapBudget(model.budget),
  };
}

function mapPlan(raw: Record<string, unknown> | null | undefined): Plan | null {
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const stepsRaw = Array.isArray(raw.steps) ? raw.steps : [];
  const steps = stepsRaw.map((step) => {
    if (typeof step === "string") {
      return { title: step, detail: "" };
    }
    if (step && typeof step === "object" && !Array.isArray(step)) {
      const record = step as Record<string, unknown>;
      return {
        title: typeof record.title === "string" ? record.title : "",
        detail: typeof record.detail === "string" ? record.detail : "",
      };
    }
    return { title: String(step), detail: "" };
  });
  const files = Array.isArray(raw.files) ? raw.files.map(String) : [];
  const risks = Array.isArray(raw.risks) ? raw.risks.map(String) : [];
  return {
    summary: typeof raw.summary === "string" ? raw.summary : "",
    steps,
    files,
    validation: typeof raw.validation === "string" ? raw.validation : "",
    risks,
  };
}

function mapUsage(raw: Record<string, unknown> | null | undefined): RunUsage | null {
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const limits =
    raw.limits && typeof raw.limits === "object" && !Array.isArray(raw.limits)
      ? (raw.limits as Record<string, unknown>)
      : {};
  return {
    modelCalls: num(raw.model_calls, 0),
    toolCalls: num(raw.tool_calls, 0),
    totalTokens: num(raw.total_tokens, 0),
    maxModelCalls: num(limits.max_model_calls, num(raw.max_model_calls, 0)),
    maxToolCalls: num(limits.max_tool_calls, num(raw.max_tool_calls, 0)),
    maxTokens: num(limits.max_tokens, num(raw.max_tokens, 0)),
    elapsedSeconds: num(raw.elapsed_seconds, 0),
    maxSeconds: num(limits.max_seconds, num(raw.max_seconds, 0)),
  };
}

export function mapRun(item: RunListItem): Run {
  return {
    id: item.id,
    taskId: item.task_id,
    attempt: item.attempt,
    status: item.status,
    stopReason: item.stop_reason,
    errorCode: item.error_code,
    errorMessage: item.error_message,
    pauseRequested: Boolean(item.pause_requested),
    confirmation: item.confirmation,
    plan: mapPlan(item.plan),
    usage: mapUsage(item.usage),
    sourceUnchanged: item.source_unchanged,
    createdAt: item.created_at,
    startedAt: item.started_at,
    finishedAt: item.finished_at,
  };
}

export function mapTaskSummary(item: TaskListItem): TaskSummary {
  return {
    id: item.id,
    title: item.title || item.id,
    status: item.status,
    updatedAt: item.updated_at ?? item.created_at ?? new Date().toISOString(),
    latestRunStatus: item.latest_run?.status ?? null,
  };
}

export function mapEvent(event: {
  id: number;
  type: string;
  payload: Record<string, unknown>;
  created_at: string | null;
}): TaskEvent {
  return {
    id: event.id,
    type: event.type,
    at: event.created_at ?? "",
    summary: eventSummary(event),
    payload: event.payload ?? {},
  };
}

export function mapModelSettings(response: ModelSettingsResponse): ModelSettings {
  return {
    configured: response.configured,
    source: response.source,
    provider: response.provider,
    baseUrl: response.base_url,
    model: response.model,
    apiKeyHint: response.api_key_hint,
    timeoutSeconds: response.timeout_seconds,
    maxRetries: response.max_retries,
    updatedAt: response.updated_at,
  };
}
