import { ApiClientError } from "../api/client";

export function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiClientError && error.status === 401) {
    return "访问令牌无效或未配置";
  }
  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }
  return fallback;
}

export function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiClientError && error.status === 401;
}

export function isApiErrorCode(error: unknown, code: string): boolean {
  return error instanceof ApiClientError && error.code === code;
}

export function errorCodeOf(error: unknown): string | null {
  return error instanceof ApiClientError ? error.code : null;
}
