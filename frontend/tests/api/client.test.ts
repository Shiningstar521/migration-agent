import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiClientError,
  apiFetch,
  getToken,
  parseErrorResponse,
  setToken,
} from "../../src/api/client";

afterEach(() => {
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("parseErrorResponse", () => {
  it("parses the unified error envelope", () => {
    const err = parseErrorResponse(409, {
      error: { code: "run_not_resumable", message: "not resumable" },
    });
    expect(err).toBeInstanceOf(ApiClientError);
    expect(err.status).toBe(409);
    expect(err.code).toBe("run_not_resumable");
    expect(err.message).toBe("not resumable");
  });

  it("falls back to FastAPI detail arrays", () => {
    const err = parseErrorResponse(422, {
      detail: [{ loc: ["body", "image"], msg: "invalid" }],
    });
    expect(err.code).toBe("invalid_request");
    expect(err.message).toContain("body.image");
  });

  it("uses a generic fallback for unknown bodies", () => {
    const err = parseErrorResponse(500, "oops");
    expect(err.code).toBe("http_error");
    expect(err.message).toContain("500");
  });
});

it("sends the session token and parses JSON", async () => {
  setToken("secret");
  expect(getToken()).toBe("secret");
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );
  const result = await apiFetch<{ ok: boolean }>(
    "/tasks",
    {},
    fetchMock as unknown as typeof fetch,
  );
  expect(result.ok).toBe(true);
  const init = fetchMock.mock.calls[0][1] as RequestInit;
  expect(new Headers(init.headers).get("Authorization")).toBe("Bearer secret");
  setToken(null);
  expect(getToken()).toBeNull();
});

it("throws ApiClientError with the unified body", async () => {
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(
      JSON.stringify({
        error: { code: "path_not_allowed", message: "source is outside the allowed roots" },
      }),
      { status: 422 },
    ),
  );
  await expect(
    apiFetch("/tasks", { method: "POST" }, fetchMock as unknown as typeof fetch),
  ).rejects.toMatchObject({
    status: 422,
    code: "path_not_allowed",
  });
});

it("treats whitespace-only tokens as absent", () => {
  setToken("   ");
  expect(getToken()).toBeNull();
});
