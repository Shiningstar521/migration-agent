/** HTTP contracts mirroring backend/src/migration_agent/api/schemas.py. */
export type Status =
  | "pending"
  | "queued"
  | "running"
  | "awaiting_confirmation"
  | "paused"
  | "interrupted"
  | "succeeded"
  | "failed"
  | "cancelled";

export type RunStatus = Exclude<Status, "pending">;
export type TaskStatus = Status;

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
  max_repeated_calls: number;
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
  status: TaskStatus;
  title: string;
  description: string | null;
  source_path: string;
  source_commit: string | null;
  acceptance_path: string;
  target_project: string | null;
  validation_mode: "host" | "docker";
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
  plan: Record<string, unknown> | null;
  usage: Record<string, unknown> | null;
  recovery_attempts: number;
  recovery_not_before: string | null;
  pause_requested: boolean;
  source_unchanged: boolean | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface TaskDetail {
  id: string;
  status: TaskStatus;
  source_path: string;
  acceptance_path: string;
}

export interface TaskResponse {
  task: TaskModel;
  runs: RunListItem[];
}

export interface TaskListItem {
  id: string;
  status: TaskStatus;
  title: string;
  description: string | null;
  source_path: string;
  acceptance_path: string;
  validation_mode: "host" | "docker";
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
  run: RunListItem;
  task: TaskDetail;
  events: EventModel[];
  artifacts: ArtifactModel[];
  preflight: PreflightResponse | null;
}

export interface PreflightResponse {
  schema_version: number;
  run_id: string;
  task_id: string;
  status: string;
  resumable: boolean;
  required_action: string;
  checks: { name?: string; ok?: boolean; detail?: unknown; [key: string]: unknown }[];
  errors: string[];
  repair_actions: string[];
  graph: Record<string, unknown> | null;
}

export interface EventListResponse {
  events: EventModel[];
}

export interface ArtifactListResponse {
  artifacts: ArtifactModel[];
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
  plan: Record<string, unknown> | null;
  confirmed: boolean;
  validation: ValidationArtifact | null;
  changed_files: string[];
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

export interface PauseResponse {
  run_id: string;
  task_id: string;
  status: RunStatus;
  pause_requested: boolean;
}

export interface ModelSettingsResponse {
  configured: boolean;
  source: "settings" | "env" | "none";
  provider: string;
  base_url: string;
  model: string;
  api_key_hint: string;
  timeout_seconds: number;
  max_retries: number;
  updated_at: string | null;
}

export interface ModelSettingsUpdateRequest {
  provider?: string;
  base_url?: string;
  model?: string;
  api_key?: string;
  timeout_seconds?: number;
  max_retries?: number;
}

export interface ModelTestResponse {
  ok: boolean;
  model: string;
  latency_ms: number;
}

export interface ChatMessageModel {
  id: number;
  task_id: string;
  role: "user" | "assistant";
  content: string;
  metadata: Record<string, unknown>;
  created_at: string | null;
}

export interface ChatMessageListResponse {
  messages: ChatMessageModel[];
  limit: number;
  before_id: number | null;
  has_more: boolean;
}

export interface ReviewChangedFile {
  path: string;
  additions: number;
  deletions: number;
}

export interface ReviewSummaryResponse {
  run_id: string;
  task_id: string;
  status: string;
  stop_reason: string | null;
  error_code: string | null;
  error_message: string | null;
  source_unchanged: boolean | null;
  finished_at: string | null;
  changed_files: ReviewChangedFile[];
  total_additions: number;
  total_deletions: number;
  validation: ValidationArtifact | null;
  usage: Record<string, unknown> | null;
  artifacts: ArtifactModel[];
}

export interface FileSnapshotArtifact {
  schema_version: number;
  files: Record<string, string>;
  contents: Record<string, string>;
}

/** Draft / start request payload (snake_case, matching the API). */
export interface DraftPayload {
  title?: string;
  description?: string;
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

/* ------------------------------------------------------------------ views */

export interface PlanStep {
  title: string;
  detail: string;
}

export interface Plan {
  summary: string;
  steps: PlanStep[];
  files: string[];
  validation: string;
  risks: string[];
}

export interface RunUsage {
  modelCalls: number;
  toolCalls: number;
  totalTokens: number;
  maxModelCalls: number;
  maxToolCalls: number;
  maxTokens: number;
  elapsedSeconds?: number;
  maxSeconds?: number;
}

export interface Run {
  id: string;
  taskId: string;
  attempt: number;
  status: RunStatus;
  stopReason: string | null;
  errorCode: string | null;
  errorMessage: string | null;
  pauseRequested: boolean;
  confirmation: string | null;
  plan: Plan | null;
  usage: RunUsage | null;
  sourceUnchanged: boolean | null;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
}

export interface TaskEvent {
  id: number;
  type: string;
  at: string;
  summary: string;
  payload: Record<string, unknown>;
}

export interface ChatMessage {
  id: string;
  serverId?: number;
  role: "user" | "assistant";
  content: string;
  createdAt: string;
  streaming?: boolean;
  aborted?: boolean;
}

export interface Budget extends BudgetRequest {}

export interface Task {
  id: string;
  title: string;
  description: string | null;
  status: TaskStatus;
  updatedAt: string;
  source: string;
  acceptance: string;
  workspaceRoot: string;
  validationMode: "host" | "docker";
  targetProject: string | null;
  modelName: string | null;
  image: string | null;
  timeoutSeconds: number;
  maxContextFiles: number;
  maxContextBytes: number;
  sourceCommit: string | null;
  scopeInclude: string[];
  scopeExclude: string[];
  coreFiles: string[];
  budget: Budget;
}

export interface TaskSummary {
  id: string;
  title: string;
  status: TaskStatus;
  updatedAt: string;
  latestRunStatus: RunStatus | null;
}

export interface TaskWorkspaceData {
  task: Task;
  runs: Run[];
}

export interface ModelSettings {
  configured: boolean;
  source: "settings" | "env" | "none";
  provider: string;
  baseUrl: string;
  model: string;
  apiKeyHint: string;
  timeoutSeconds: number;
  maxRetries: number;
  updatedAt: string | null;
}

export interface ReviewFileView {
  path: string;
  oldPath: string;
  status: "M" | "A" | "D";
  patch: string;
  original: string;
  modified: string | null;
  error: string | null;
}

export interface ReviewData {
  summary: ReviewSummaryResponse;
  files: ReviewFileView[];
  validation: ValidationArtifact | null;
  warnings: string[];
}

export interface DirectoryBrowseResponse {
  path: string;
  roots: string[];
  directories: string[];
  files: string[];
}

export interface NativePickPayload {
  name: string;
  kind: "dir" | "file";
  samples: string[];
  file_size: number | null;
}

export interface NativePickResolveResponse {
  path: string;
  roots: string[];
  candidates: string[];
}
