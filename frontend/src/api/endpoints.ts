import { apiBase, apiFetch, authHeaders, parseErrorResponse } from "./client";
import type {
  ArtifactListResponse,
  CancelResponse,
  EventListResponse,
  QueuedResponse,
  RunResultResponse,
  StatusResponse,
  TaskCreateRequest,
  TaskListResponse,
  TaskResponse,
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

export function listTasks(limit = 50, offset = 0): Promise<TaskListResponse> {
  return apiFetch<TaskListResponse>(`/tasks?limit=${limit}&offset=${offset}`);
}

export function createTask(payload: TaskCreateRequest): Promise<QueuedResponse> {
  return apiFetch<QueuedResponse>("/tasks", jsonRequest("POST", payload));
}

export function getTask(taskId: string): Promise<TaskResponse> {
  return apiFetch<TaskResponse>(`/tasks/${idPart(taskId)}`);
}

export function getRun(runId: string): Promise<StatusResponse> {
  return apiFetch<StatusResponse>(`/runs/${idPart(runId)}`);
}

export function listEvents(
  runId: string,
  afterId = 0,
  limit = 200,
): Promise<EventListResponse> {
  return apiFetch<EventListResponse>(
    `/runs/${idPart(runId)}/events?after_id=${afterId}&limit=${limit}`,
  );
}

export function confirmRun(
  runId: string,
  approved: boolean,
): Promise<QueuedResponse | RunResultResponse> {
  return apiFetch<QueuedResponse | RunResultResponse>(
    `/runs/${idPart(runId)}/confirm`,
    jsonRequest("POST", { approved }),
  );
}

export function cancelRun(runId: string): Promise<CancelResponse> {
  return apiFetch<CancelResponse>(`/runs/${idPart(runId)}/cancel`, jsonRequest("POST"));
}

export function resumeRun(runId: string): Promise<QueuedResponse> {
  return apiFetch<QueuedResponse>(`/runs/${idPart(runId)}/resume`, jsonRequest("POST"));
}

export function listArtifacts(runId: string): Promise<ArtifactListResponse> {
  return apiFetch<ArtifactListResponse>(`/runs/${idPart(runId)}/artifacts`);
}

export async function downloadArtifact(runId: string, kind: string): Promise<Blob> {
  const response = await fetch(
    `${apiBase()}/runs/${idPart(runId)}/artifacts/${idPart(kind)}`,
    { headers: authHeaders() },
  );
  if (!response.ok) {
    const text = await response.text();
    let body: unknown = text;
    try {
      body = text ? JSON.parse(text) : null;
    } catch {
      // Keep raw text for the generic error path.
    }
    throw parseErrorResponse(response.status, body);
  }
  return response.blob();
}

export function eventStreamUrl(runId: string, afterId: number): string {
  return `${apiBase()}/runs/${idPart(runId)}/events/stream?after_id=${afterId}`;
}
