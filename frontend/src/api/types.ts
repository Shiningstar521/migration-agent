export type Status =
  | "pending"
  | "queued"
  | "running"
  | "awaiting_confirmation"
  | "interrupted"
  | "succeeded"
  | "failed"
  | "cancelled";

export type RunStatus = Exclude<Status, "pending">;

export interface EventModel {
  id: number;
  type: string;
  payload: Record<string, unknown>;
  created_at: string | null;
}

export interface ArtifactModel {
  kind: string;
  relative_path: string;
  sha256: string;
  byte_count: number;
}

export interface ValidationArtifact {
  passed?: boolean;
  returncode?: number | null;
  timed_out?: boolean;
  stdout?: string;
  stderr?: string;
  artifact_directory?: string | null;
  mode?: string;
  stripped_infrastructure?: string[];
  [key: string]: unknown;
}

export interface Plan {
  summary?: unknown;
  files?: unknown;
  steps?: unknown;
  validation?: unknown;
  risks?: unknown;
  [key: string]: unknown;
}

export interface RunDetail {
  id: string;
  task_id: string;
  status: RunStatus;
  stop_reason: string | null;
  thread_id: string;
  workspace_path: string;
  start_checkpoint: string | null;
  result_checkpoint: string | null;
  plan: Plan | null;
  confirmation: string | null;
  confirmed_at: string | null;
  usage: Record<string, unknown> | null;
  recovery_attempts: number;
  recovery_not_before: string | null;
  source_unchanged: boolean | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface TaskDetail {
  id: string;
  status: Status;
  source_path: string;
  acceptance_path: string;
}

export interface BudgetRequest {
  max_model_calls: number;
  max_tool_calls: number;
  max_repair_rounds: number;
  max_tokens: number;
  max_seconds: number;
  max_execute_turns: number;
  max_plan_attempts: number;
  max_tool_failures: number;
  max_context_chars: number;
}

export interface RunConfig {
  timeout_seconds?: number;
  model_name?: string | null;
  max_context_files?: number;
  max_context_bytes?: number;
  [key: string]: unknown;
}

export interface TaskModel {
  id: string;
  status: Status;
  source_path: string;
  source_commit: string | null;
  acceptance_path: string;
  target_project: string | null;
  validation_mode: string;
  image: string | null;
  workspace_root: string;
  scope_include: string[];
  scope_exclude: string[];
  core_files: string[];
  budget: Partial<BudgetRequest> & Record<string, unknown>;
  run_config: RunConfig;
  created_at: string | null;
  updated_at: string | null;
}

export interface RunListItem {
  id: string;
  task_id: string;
  attempt: number;
  status: RunStatus;
  thread_id: string;
  workspace_path: string;
  start_checkpoint: string | null;
  result_checkpoint: string | null;
  stop_reason: string | null;
  confirmation: string | null;
  confirmed_at: string | null;
  plan: Plan | null;
  usage: Record<string, unknown> | null;
  recovery_attempts: number;
  recovery_not_before: string | null;
  source_unchanged: boolean | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface TaskResponse {
  task: TaskModel;
  runs: RunListItem[];
}

export interface TaskListItem {
  id: string;
  status: Status;
  source_path: string;
  acceptance_path: string;
  validation_mode: string;
  created_at: string | null;
  updated_at: string | null;
  latest_run: RunListItem | null;
}

export interface TaskListResponse {
  items: TaskListItem[];
  limit: number;
  offset: number;
}

export interface StatusResponse {
  run: RunDetail;
  task: TaskDetail;
  events: EventModel[];
  artifacts: ArtifactModel[];
  preflight: Record<string, unknown> | null;
}

export interface QueuedResponse {
  run_id: string;
  task_id: string;
  thread_id: string;
  status: Status;
  enqueued: "start" | "resume";
}

export interface RunResultResponse {
  schema_version?: number;
  run_id: string;
  task_id: string;
  thread_id: string;
  status: Status;
  stop_reason: string | null;
  plan: Plan | null;
  confirmed: boolean;
  validation: ValidationArtifact | null;
  changed_files: string[];
  diff: string | null;
  usage: Record<string, unknown>;
  source_unchanged: boolean | null;
  error: string | null;
  finished_at: string | null;
  [key: string]: unknown;
}

export interface CancelResponse {
  run_id: string;
  task_id: string;
  cancelled: boolean;
}

export interface ArtifactListResponse {
  artifacts: ArtifactModel[];
}

export interface EventListResponse {
  events: EventModel[];
}

export interface TaskCreateRequest {
  source: string;
  acceptance: string;
  workspace_root: string;
  validation_mode: "host" | "docker";
  target_project?: string | null;
  image?: string;
  timeout_seconds?: number;
  budget?: BudgetRequest;
  max_context_files?: number;
  max_context_bytes?: number;
  model_name?: string | null;
  scope_include?: string[];
  scope_exclude?: string[];
  core_files?: string[];
  source_commit?: string | null;
}

export interface FileSnapshotArtifact {
  schema_version: number;
  files: Record<string, string>;
  contents: Record<string, string>;
}

export interface ResultArtifact {
  schema_version?: number;
  status?: string;
  stop_reason?: string | null;
  validation?: ValidationArtifact | null;
  changed_files?: string[];
  diff?: string | null;
  usage?: Record<string, unknown>;
  source_unchanged?: boolean | null;
  error?: string | null;
  plan?: Plan | null;
  confirmation?: string | null;
  [key: string]: unknown;
}
