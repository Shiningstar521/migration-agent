import { apiFetch, apiFetchBlob } from "./client";
import { streamFetch } from "./events";
import {
  mapEvent,
  mapModelSettings,
  mapRun,
  mapTask,
  mapTaskSummary,
} from "./mappers";
import type {
  ArtifactListResponse,
  CancelResponse,
  ChatMessageListResponse,
  DirectoryBrowseResponse,
  DraftPayload,
  NativePickPayload,
  NativePickResolveResponse,
  EventListResponse,
  ModelSettings,
  ModelSettingsResponse,
  ModelSettingsUpdateRequest,
  ModelTestResponse,
  PauseResponse,
  PreflightResponse,
  QueuedResponse,
  ReviewSummaryResponse,
  Run,
  RunResultResponse,
  StatusResponse,
  TaskEvent,
  TaskListResponse,
  TaskModel,
  TaskResponse,
  TaskSummary,
  TaskWorkspaceData,
  EventModel,
} from "./types";

function idPart(value: string): string {
  return encodeURIComponent(value);
}

function jsonRequest(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  };
}

export async function listTasks(limit = 50, offset = 0): Promise<TaskSummary[]> {
  const response = await apiFetch<TaskListResponse>(`/tasks?limit=${limit}&offset=${offset}`);
  return response.items.map(mapTaskSummary);
}

export async function getTask(taskId: string): Promise<TaskWorkspaceData> {
  const response = await apiFetch<TaskResponse>(`/tasks/${idPart(taskId)}`);
  return {
    task: mapTask(response.task),
    runs: response.runs.map(mapRun),
  };
}

export async function createDraft(payload: DraftPayload): Promise<TaskModel> {
  return apiFetch<TaskModel>("/tasks/drafts", jsonRequest("POST", payload));
}

export async function updateDraft(
  taskId: string,
  payload: DraftPayload | Partial<DraftPayload>,
): Promise<TaskModel> {
  return apiFetch<TaskModel>(`/tasks/${idPart(taskId)}`, jsonRequest("PATCH", payload));
}

export async function deleteDraft(taskId: string): Promise<void> {
  await apiFetch<void>(`/tasks/${idPart(taskId)}`, { method: "DELETE" });
}

export async function startDraft(taskId: string): Promise<QueuedResponse> {
  return apiFetch<QueuedResponse>(`/tasks/${idPart(taskId)}/start`, { method: "POST" });
}

export async function getRun(runId: string): Promise<Run> {
  const response = await apiFetch<StatusResponse>(`/runs/${idPart(runId)}`);
  return mapRun(response.run);
}

export async function getPreflight(runId: string): Promise<PreflightResponse | null> {
  const response = await apiFetch<StatusResponse>(`/runs/${idPart(runId)}/status?preflight=true`);
  return response.preflight;
}

export async function listEvents(
  runId: string,
  afterId = 0,
  limit = 1_000,
): Promise<TaskEvent[]> {
  const response = await apiFetch<EventListResponse>(
    `/runs/${idPart(runId)}/events?after_id=${afterId}&limit=${limit}`,
  );
  return response.events.map(mapEvent);
}

/** Raw event DTOs for the SSE stream consumer (which owns framing). */
export async function listRawEvents(
  runId: string,
  afterId = 0,
  limit = 500,
): Promise<EventModel[]> {
  const response = await apiFetch<EventListResponse>(
    `/runs/${idPart(runId)}/events?after_id=${afterId}&limit=${limit}`,
  );
  return response.events;
}

export async function confirmRun(
  runId: string,
  approved: boolean,
): Promise<QueuedResponse | RunResultResponse> {
  return apiFetch<QueuedResponse | RunResultResponse>(
    `/runs/${idPart(runId)}/confirm`,
    jsonRequest("POST", { approved }),
  );
}

export async function pauseRun(runId: string): Promise<PauseResponse> {
  return apiFetch<PauseResponse>(`/runs/${idPart(runId)}/pause`, { method: "POST" });
}

export async function resumeRun(runId: string): Promise<QueuedResponse> {
  return apiFetch<QueuedResponse>(`/runs/${idPart(runId)}/resume`, { method: "POST" });
}

export async function topupBudget(
  runId: string,
  increments: Partial<Record<"max_model_calls" | "max_tool_calls" | "max_repair_rounds" | "max_tokens" | "max_execute_turns" | "max_seconds", number>>,
): Promise<QueuedResponse> {
  return apiFetch<QueuedResponse>(`/runs/${idPart(runId)}/budget-topup`, jsonRequest("POST", increments));
}

export async function cancelRun(runId: string): Promise<CancelResponse> {
  return apiFetch<CancelResponse>(`/runs/${idPart(runId)}/cancel`, { method: "POST" });
}

export async function listArtifacts(runId: string): Promise<ArtifactListResponse> {
  return apiFetch<ArtifactListResponse>(`/runs/${idPart(runId)}/artifacts`);
}

export async function listChatMessages(
  taskId: string,
  beforeId?: number,
  limit = 50,
): Promise<ChatMessageListResponse> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (beforeId !== undefined) {
    query.set("before_id", String(beforeId));
  }
  return apiFetch<ChatMessageListResponse>(`/tasks/${idPart(taskId)}/messages?${query.toString()}`);
}

export async function postChatMessage(
  taskId: string,
  content: string,
  signal: AbortSignal,
): Promise<Response> {
  return streamFetch(
    `/tasks/${idPart(taskId)}/messages`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
      signal,
    },
    fetch,
  );
}

export async function getReviewSummary(
  runId: string,
  signal?: AbortSignal,
): Promise<ReviewSummaryResponse> {
  return apiFetch<ReviewSummaryResponse>(
    `/runs/${idPart(runId)}/review`,
    signal ? { signal } : undefined,
  );
}

export async function fetchArtifactBlob(
  runId: string,
  kind: string,
  signal?: AbortSignal,
): Promise<Blob> {
  return apiFetchBlob(`/runs/${idPart(runId)}/artifacts/${idPart(kind)}`, fetch, signal);
}

export async function fetchArtifactText(
  runId: string,
  kind: string,
  signal?: AbortSignal,
): Promise<string> {
  const blob = await fetchArtifactBlob(runId, kind, signal);
  return blob.text();
}

export async function browseDirectories(
  path?: string,
  signal?: AbortSignal,
): Promise<DirectoryBrowseResponse> {
  const query = path ? `?path=${encodeURIComponent(path)}` : "";
  return apiFetch<DirectoryBrowseResponse>(
    `/fs/browse${query}`,
    signal ? { signal } : undefined,
  );
}

export async function resolveNativePick(
  payload: NativePickPayload,
): Promise<NativePickResolveResponse> {
  return apiFetch<NativePickResolveResponse>(
    "/fs/resolve-native",
    jsonRequest("POST", payload),
  );
}

export async function getModelSettings(): Promise<ModelSettings> {
  return mapModelSettings(await apiFetch<ModelSettingsResponse>("/settings/model"));
}

export async function updateModelSettings(
  payload: ModelSettingsUpdateRequest,
): Promise<ModelSettings> {
  return mapModelSettings(
    await apiFetch<ModelSettingsResponse>("/settings/model", jsonRequest("PUT", payload)),
  );
}

export async function deleteModelSettings(): Promise<void> {
  await apiFetch<void>("/settings/model", { method: "DELETE" });
}

export async function testModelSettings(
  payload: ModelSettingsUpdateRequest,
): Promise<ModelTestResponse> {
  return apiFetch<ModelTestResponse>("/settings/model/test", jsonRequest("POST", payload));
}
