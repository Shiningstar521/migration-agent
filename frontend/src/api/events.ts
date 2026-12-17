import { getToken } from "../lib/token";
import { ApiClientError, apiBase, authHeaders, parseErrorResponse, readErrorBody } from "./client";
import type { EventModel } from "./types";

export interface SseFrame {
  id: number | null;
  event: string | null;
  data: string;
}

const STREAM_TERMINAL = new Set(["succeeded", "failed", "cancelled", "interrupted"]);

export function isStreamTerminal(status: string): boolean {
  return STREAM_TERMINAL.has(status);
}

export function parseSseBuffer(buffer: string): { frames: SseFrame[]; rest: string; comments: string[] } {
  const frames: SseFrame[] = [];
  const comments: string[] = [];
  let rest = buffer;
  let match = /\r?\n\r?\n/.exec(rest);
  while (match) {
    const frameText = rest.slice(0, match.index);
    rest = rest.slice(match.index + match[0].length);
    const frame = parseFrame(frameText, comments);
    if (frame) {
      frames.push(frame);
    }
    match = /\r?\n\r?\n/.exec(rest);
  }
  return { frames, rest, comments };
}

function parseFrame(frameText: string, comments: string[]): SseFrame | null {
  let id: number | null = null;
  let eventName: string | null = null;
  const dataLines: string[] = [];
  for (const line of frameText.split(/\r?\n/)) {
    if (!line) {
      continue;
    }
    if (line.startsWith(":")) {
      comments.push(line.slice(1).trim());
      continue;
    }
    const separator = line.indexOf(":");
    const field = separator === -1 ? line : line.slice(0, separator);
    let value = separator === -1 ? "" : line.slice(separator + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }
    if (field === "id") {
      const parsed = Number(value.trim());
      id = Number.isInteger(parsed) && parsed > 0 ? parsed : null;
    } else if (field === "event") {
      eventName = value.trim() || null;
    } else if (field === "data") {
      dataLines.push(value);
    }
  }
  if (dataLines.length === 0) {
    return null;
  }
  const data = dataLines.join("\n");
  return data ? { id, event: eventName, data } : null;
}

function parseEventFrame(frame: SseFrame): EventModel | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(frame.data);
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return null;
  }
  const record = parsed as Record<string, unknown>;
  const id = record.id;
  if (typeof id !== "number" || !Number.isInteger(id) || id <= 0) {
    return null;
  }
  const type =
    typeof record.type === "string"
      ? record.type
      : typeof frame.event === "string"
        ? frame.event
        : "";
  if (!type) {
    return null;
  }
  const payload =
    typeof record.payload === "object" && record.payload !== null && !Array.isArray(record.payload)
      ? (record.payload as Record<string, unknown>)
      : {};
  return {
    id,
    type,
    payload,
    created_at: typeof record.created_at === "string" ? record.created_at : null,
  };
}

function defaultSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const onAbort = () => {
      window.clearTimeout(timer);
      resolve();
    };
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

export interface RunEventStreamOptions {
  runId: string;
  initialAfterId: number;
  signal: AbortSignal;
  onEvent: (event: EventModel) => void;
  onStatus?: () => void;
  getRunStatus: () => Promise<{ status: string }>;
  fetchEvents: (afterId: number) => Promise<EventModel[]>;
  onError?: (error: unknown) => void;
  fetchImpl?: typeof fetch;
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>;
  getToken?: () => string | null;
}

const INITIAL_BACKOFF_MS = 1_000;
const MAX_BACKOFF_MS = 10_000;

/**
 * Consume the backend run SSE stream: replay missed events, attach with
 * Last-Event-ID, stream until terminal status and retry with backoff.
 */
export async function consumeRunEventStream(options: RunEventStreamOptions): Promise<void> {
  const { runId, initialAfterId, signal, onEvent, onStatus, getRunStatus, fetchEvents, onError } =
    options;
  const fetchImpl = options.fetchImpl ?? fetch;
  const sleep = options.sleep ?? defaultSleep;
  const tokenGetter = options.getToken ?? getToken;
  let cursor = initialAfterId;
  let backoff = INITIAL_BACKOFF_MS;

  const emit = (event: EventModel) => {
    if (signal.aborted || event.id <= cursor) {
      return;
    }
    cursor = event.id;
    backoff = INITIAL_BACKOFF_MS;
    onEvent(event);
  };

  while (!signal.aborted) {
    try {
      const missed = await fetchEvents(cursor);
      if (signal.aborted) {
        return;
      }
      for (const event of [...missed].sort((a, b) => a.id - b.id)) {
        emit(event);
      }
      if (signal.aborted) {
        return;
      }
      const headers = new Headers({
        Accept: "text/event-stream",
        "Cache-Control": "no-cache",
        "Last-Event-ID": String(cursor),
      });
      const token = tokenGetter();
      if (token) {
        headers.set("Authorization", `Bearer ${token}`);
      }
      const response = await fetchImpl(
        `${apiBase()}/runs/${encodeURIComponent(runId)}/events/stream?after_id=${cursor}`,
        { headers, signal, cache: "no-store" },
      );
      if (!response.ok) {
        throw parseErrorResponse(response.status, await readErrorBody(response));
      }
      if (response.body) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        try {
          while (!signal.aborted) {
            const { value, done } = await reader.read();
            if (done) {
              break;
            }
            buffer += decoder.decode(value, { stream: true });
            const parsed = parseSseBuffer(buffer);
            buffer = parsed.rest;
            for (const frame of parsed.frames) {
              const event = parseEventFrame(frame);
              if (event) {
                emit(event);
              }
            }
          }
          buffer += decoder.decode();
          if (!signal.aborted && buffer.trim()) {
            const tail = parseSseBuffer(`${buffer}\n\n`);
            for (const frame of tail.frames) {
              const event = parseEventFrame(frame);
              if (event) {
                emit(event);
              }
            }
          }
        } finally {
          reader.releaseLock();
        }
      }
    } catch (error) {
      if (signal.aborted) {
        return;
      }
      if (error instanceof ApiClientError && error.status >= 400 && error.status < 500) {
        onError?.(error);
        return;
      }
      onError?.(error);
    }
    if (signal.aborted) {
      return;
    }
    try {
      const run = await getRunStatus();
      if (signal.aborted) {
        return;
      }
      onStatus?.();
      if (isStreamTerminal(run.status)) {
        return;
      }
    } catch (error) {
      if (signal.aborted) {
        return;
      }
      onError?.(error);
    }
    await sleep(backoff, signal);
    backoff = Math.min(backoff * 2, MAX_BACKOFF_MS);
  }
}

/** Authorization-aware fetch for streaming endpoints (run SSE and chat SSE). */
export async function streamFetch(
  path: string,
  init: RequestInit = {},
  fetchImpl: typeof fetch = fetch,
): Promise<Response> {
  const headers = authHeaders({ Accept: "text/event-stream", ...(init.headers ?? {}) });
  const response = await fetchImpl(`${apiBase()}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (!response.ok) {
    throw parseErrorResponse(response.status, await readErrorBody(response));
  }
  return response;
}
