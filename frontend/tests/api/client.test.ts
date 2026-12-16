import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiClientError,
  apiFetch,
  authHeaders,
  parseErrorResponse,
} from "../../src/api/client";
import { errorMessage } from "../../src/lib/api";
import { clearToken, getToken, setToken } from "../../src/lib/token";

describe("api client auth & errors", () => {
  afterEach(() => {
    clearToken();
    vi.restoreAllMocks();
  });

  it("attaches the bearer token only when configured, and clears it", () => {
    expect(authHeaders().has("Authorization")).toBe(false);
    setToken("secret-token");
    expect(getToken()).toBe("secret-token");
    expect(authHeaders().get("Authorization")).toBe("Bearer secret-token");
    clearToken();
    expect(getToken()).toBeNull();
    expect(authHeaders().has("Authorization")).toBe(false);
  });

  it("sends Authorization and JSON on apiFetch and handles 204", async () => {
    setToken("tok");
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    const result = await apiFetch<void>("/tasks/x", { method: "DELETE" }, fetchMock as unknown as typeof fetch);
    expect(result).toBeUndefined();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/tasks/x");
    expect((init.headers as Headers).get("Authorization")).toBe("Bearer tok");
  });

  it("parses error detail reason and maps 401 to the inline token prompt", async () => {
    const failed = parseErrorResponse(400, {
      error: {
        code: "model_test_failed",
        message: "model connection test failed: invalid_key",
        detail: { reason: "invalid_key" },
      },
    });
    expect(failed.code).toBe("model_test_failed");
    expect(failed.detail).toEqual({ reason: "invalid_key" });

    const unauthorized = new ApiClientError(401, "unauthorized", "missing bearer token");
    expect(errorMessage(unauthorized, "fallback")).toBe("访问令牌无效或未配置");
    expect(errorMessage(new Error("boom"), "fallback")).toBe("boom");
  });

  it("throws ApiClientError with parsed body for non-ok responses", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ error: { code: "task_not_found", message: "task not found" } }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        }),
    );
    await expect(
      apiFetch("/tasks/missing", {}, fetchMock as unknown as typeof fetch),
    ).rejects.toMatchObject({ status: 404, code: "task_not_found" });
  });
});
