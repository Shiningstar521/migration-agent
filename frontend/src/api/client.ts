const TOKEN_KEY = "migration-agent-token";

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
  }
}

export function apiBase(): string {
  const raw = import.meta.env.VITE_API_BASE ?? "/api";
  const trimmed = raw.replace(/\/+$/, "");
  return trimmed || "";
}

export function getToken(): string | null {
  try {
    const value = sessionStorage.getItem(TOKEN_KEY);
    const trimmed = value?.trim();
    return trimmed ? trimmed : null;
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    const trimmed = token?.trim();
    if (!trimmed) {
      sessionStorage.removeItem(TOKEN_KEY);
      return;
    }
    sessionStorage.setItem(TOKEN_KEY, trimmed);
  } catch {
    // Storage can be unavailable in restricted browser contexts.
  }
}

export function authHeaders(extra?: HeadersInit): Headers {
  const headers = new Headers(extra);
  const token = getToken();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  return headers;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function validationDetailMessage(details: unknown): string {
  if (!Array.isArray(details)) {
    return "";
  }
  const parts: string[] = [];
  for (const item of details) {
    if (!isRecord(item)) {
      continue;
    }
    const loc = Array.isArray(item.loc) ? item.loc.map(String).join(".") : "";
    const msg = typeof item.msg === "string" ? item.msg : "invalid value";
    parts.push(loc ? `${loc}: ${msg}` : msg);
  }
  return parts.join("; ");
}

export function parseErrorResponse(status: number, body: unknown): ApiClientError {
  if (isRecord(body) && isRecord(body.error)) {
    const code = typeof body.error.code === "string" ? body.error.code : "http_error";
    const message =
      typeof body.error.message === "string"
        ? body.error.message
        : `request failed (HTTP ${status})`;
    return new ApiClientError(status, code, message);
  }
  const detailMessage = isRecord(body) ? validationDetailMessage(body.detail) : "";
  if (detailMessage) {
    return new ApiClientError(status, "invalid_request", detailMessage);
  }
  return new ApiClientError(status, "http_error", `request failed (HTTP ${status})`);
}

async function readErrorBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  fetchImpl: typeof fetch = fetch,
): Promise<T> {
  const headers = authHeaders(init.headers);
  const response = await fetchImpl(`${apiBase()}${path}`, { ...init, headers });
  if (!response.ok) {
    throw parseErrorResponse(response.status, await readErrorBody(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}
