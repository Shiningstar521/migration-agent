import { afterEach, describe, expect, it, vi } from "vitest";

import { consumeChatStream } from "../../src/api/chatStream";
import { consumeRunEventStream, parseSseBuffer } from "../../src/api/events";
import type { EventModel } from "../../src/api/types";
import { clearToken, setToken } from "../../src/lib/token";

function streamResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
  return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

function streamResponseBytes(chunks: Uint8Array[]): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(chunk);
      }
      controller.close();
    },
  });
  return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

function sseEvent(id: number, type: string, payload: Record<string, unknown> = {}): string {
  return `id: ${id}\nevent: ${type}\ndata: ${JSON.stringify({
    id,
    type,
    payload,
    created_at: "2026-01-01T00:00:00Z",
  })}\n\n`;
}

function eventModel(id: number, type = "model_called"): EventModel {
  return { id, type, payload: { n: id }, created_at: "2026-01-01T00:00:00Z" };
}

describe("SSE parsing", () => {
  it("parses multiple frames, comments and multiline data with CRLF", () => {
    const buffer =
      ": keep-alive\r\n\r\nid: 3\r\nevent: delta\r\ndata: line1\r\ndata: line2\r\n\r\nid: 4\r\nevent: done\r\ndata: {}\r\n\r\npartial";
    const parsed = parseSseBuffer(buffer);
    expect(parsed.comments).toEqual(["keep-alive"]);
    expect(parsed.frames).toHaveLength(2);
    expect(parsed.frames[0]).toEqual({ id: 3, event: "delta", data: "line1\nline2" });
    expect(parsed.frames[1]).toEqual({ id: 4, event: "done", data: "{}" });
    expect(parsed.rest).toBe("partial");
  });
});

describe("consumeRunEventStream", () => {
  afterEach(() => {
    clearToken();
  });

  it("replays missed events, reconnects with Last-Event-ID and stops on terminal status", async () => {
    setToken("secret");
    const requests: { url: string; headers: Headers }[] = [];
    let streamCount = 0;
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const headers = init?.headers instanceof Headers ? init.headers : new Headers(init?.headers);
      requests.push({ url, headers });
      streamCount += 1;
      if (streamCount === 1) {
        return streamResponse([sseEvent(1, "run_queued"), sseEvent(2, "run_start")]);
      }
      // Re-deliver id 3 on reconnect to verify deduplication.
      return streamResponse([sseEvent(3, "model_called"), sseEvent(4, "run_finished")]);
    });
    const fetchEvents = vi
      .fn<() => Promise<EventModel[]>>()
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([eventModel(3)]);
    const getRunStatus = vi
      .fn()
      .mockResolvedValueOnce({ status: "running" })
      .mockResolvedValueOnce({ status: "succeeded" });
    const events: number[] = [];
    const controller = new AbortController();

    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: controller.signal,
      onEvent: (event) => events.push(event.id),
      getRunStatus,
      fetchEvents,
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep: async () => undefined,
    });

    expect(events).toEqual([1, 2, 3, 4]);
    expect(fetchEvents).toHaveBeenCalledTimes(2);
    expect(fetchEvents).toHaveBeenNthCalledWith(1, 0);
    expect(fetchEvents).toHaveBeenNthCalledWith(2, 2);
    expect(requests).toHaveLength(2);
    expect(requests[0].url).toContain("after_id=0");
    expect(requests[1].url).toContain("after_id=3");
    expect(requests[1].headers.get("Last-Event-ID")).toBe("3");
    expect(requests[1].headers.get("Authorization")).toBe("Bearer secret");
    expect(getRunStatus).toHaveBeenCalledTimes(2);
  });

  it("does not reconnect when the run is already terminal after the stream closes", async () => {
    const fetchImpl = vi.fn(async () => streamResponse([sseEvent(1, "run_finished")]));
    const fetchEvents = vi.fn(async () => []);
    const getRunStatus = vi.fn(async () => ({ status: "failed" }));
    const sleep = vi.fn(async () => undefined);
    const controller = new AbortController();
    const events: number[] = [];
    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: controller.signal,
      onEvent: (event) => events.push(event.id),
      getRunStatus,
      fetchEvents,
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep,
    });
    expect(events).toEqual([1]);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(sleep).not.toHaveBeenCalled();
  });

  it("does not emit replayed events after the signal is aborted", async () => {
    const controller = new AbortController();
    const fetchEvents = vi.fn(async () => {
      controller.abort();
      return [eventModel(1)];
    });
    const fetchImpl = vi.fn();
    const getRunStatus = vi.fn();
    const events: number[] = [];
    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: controller.signal,
      onEvent: (event) => events.push(event.id),
      getRunStatus,
      fetchEvents,
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep: async () => undefined,
    });
    expect(events).toEqual([]);
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(getRunStatus).not.toHaveBeenCalled();
  });

  it("retries after a stream error and reports errors to onError", async () => {
    let streamCount = 0;
    const fetchImpl = vi.fn(async () => {
      streamCount += 1;
      if (streamCount === 1) {
        throw new Error("network down");
      }
      return streamResponse([sseEvent(2, "run_finished")]);
    });
    const getRunStatus = vi
      .fn()
      .mockResolvedValueOnce({ status: "running" })
      .mockResolvedValueOnce({ status: "succeeded" });
    const onError = vi.fn();
    const events: number[] = [];
    const controller = new AbortController();
    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 1,
      signal: controller.signal,
      onEvent: (event) => events.push(event.id),
      onError,
      getRunStatus,
      fetchEvents: async () => [],
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep: async () => undefined,
    });
    expect(onError).toHaveBeenCalledTimes(1);
    expect(events).toEqual([2]);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it("does not retry non-transient 4xx stream errors", async () => {
    const fetchImpl = vi.fn(
      async () =>
        new Response(JSON.stringify({ error: { code: "not_found", message: "missing" } }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        }),
    );
    const getRunStatus = vi.fn(async () => ({ status: "running" }));
    const sleep = vi.fn(async () => undefined);
    const onError = vi.fn();
    const controller = new AbortController();

    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: controller.signal,
      onEvent: vi.fn(),
      onError,
      getRunStatus,
      fetchEvents: async () => [],
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep,
    });

    expect(onError).toHaveBeenCalledTimes(1);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(getRunStatus).not.toHaveBeenCalled();
    expect(sleep).not.toHaveBeenCalled();
  });

  it("backs off when a 200 stream closes without events", async () => {
    const fetchImpl = vi.fn(async () => streamResponse([]));
    const getRunStatus = vi.fn(async () => ({ status: "running" }));
    const delays: number[] = [];
    const controller = new AbortController();
    const sleep = vi.fn(async (ms: number) => {
      delays.push(ms);
      if (delays.length >= 3) {
        controller.abort();
      }
    });

    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: controller.signal,
      onEvent: vi.fn(),
      getRunStatus,
      fetchEvents: async () => [],
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep,
    });

    expect(delays).toEqual([1000, 2000, 4000]);
    expect(fetchImpl).toHaveBeenCalledTimes(3);
  });

  it("parses SSE frames that span multiple chunks", async () => {
    const raw =
      sseEvent(1, "run_start", { step: 1 }) +
      sseEvent(2, "run_finished", { step: 2 });
    const fetchImpl = vi.fn(async () =>
      streamResponse([raw.slice(0, 13), raw.slice(13, 47), raw.slice(47)]),
    );
    const events: number[] = [];
    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: new AbortController().signal,
      onEvent: (event) => events.push(event.id),
      getRunStatus: async () => ({ status: "succeeded" }),
      fetchEvents: async () => [],
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep: async () => undefined,
    });
    expect(events).toEqual([1, 2]);
  });

  it("decodes multibyte UTF-8 split across chunks", async () => {
    const bytes = new TextEncoder().encode(
      sseEvent(1, "run_start", { text: "中文标题" }),
    );
    const marker = new TextEncoder().encode("中");
    const markerIndex = bytes.findIndex(
      (_, index) =>
        index + marker.length <= bytes.length &&
        marker.every((byte, offset) => bytes[index + offset] === byte),
    );
    expect(markerIndex).toBeGreaterThan(0);
    const fetchImpl = vi.fn(async () =>
      streamResponseBytes([
        bytes.slice(0, markerIndex + 1),
        bytes.slice(markerIndex + 1, markerIndex + 2),
        bytes.slice(markerIndex + 2),
      ]),
    );
    const received: EventModel[] = [];
    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: new AbortController().signal,
      onEvent: (event) => received.push(event),
      getRunStatus: async () => ({ status: "succeeded" }),
      fetchEvents: async () => [],
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep: async () => undefined,
    });
    expect(received).toHaveLength(1);
    expect(received[0].payload).toEqual({ text: "中文标题" });
  });

  it("stops without reconnecting or reporting an error when aborted mid-stream", async () => {
    const controller = new AbortController();
    const onError = vi.fn();
    const events: number[] = [];
    const fetchImpl = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const encoder = new TextEncoder();
      const stream = new ReadableStream<Uint8Array>({
        start(streamController) {
          streamController.enqueue(encoder.encode(sseEvent(1, "run_start")));
          init?.signal?.addEventListener("abort", () => {
            streamController.error(new DOMException("Aborted", "AbortError"));
          });
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    });
    const getRunStatus = vi.fn(async () => ({ status: "running" }));
    const sleep = vi.fn(async () => undefined);

    await consumeRunEventStream({
      runId: "run-1",
      initialAfterId: 0,
      signal: controller.signal,
      onEvent: (event) => {
        events.push(event.id);
        if (event.id === 1) {
          controller.abort();
        }
      },
      onError,
      getRunStatus,
      fetchEvents: async () => [],
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep,
    });

    expect(events).toEqual([1]);
    expect(onError).not.toHaveBeenCalled();
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(getRunStatus).not.toHaveBeenCalled();
    expect(sleep).not.toHaveBeenCalled();
  });
});

describe("consumeChatStream", () => {
  it("dispatches user_message, delta, done and error frames", async () => {
    const response = streamResponse([
      `event: user_message\ndata: {"id":1,"role":"user","content":"你好"}\n\n`,
      `event: delta\ndata: {"text":"你"}\n\nevent: delta\ndata: {"text":"好"}\n\n`,
      `event: done\ndata: {"message":{"id":2,"role":"assistant","content":"你好"}}\n\n`,
      `event: error\ndata: {"code":"chat_timeout","message":"timed out"}\n\n`,
    ]);
    const handlers = {
      onUserMessage: vi.fn(),
      onDelta: vi.fn(),
      onDone: vi.fn(),
      onError: vi.fn(),
    };
    await consumeChatStream(response, handlers);
    expect(handlers.onUserMessage).toHaveBeenCalledWith(
      expect.objectContaining({ id: 1, content: "你好" }),
    );
    expect(handlers.onDelta.mock.calls.map((call) => call[0])).toEqual(["你", "好"]);
    expect(handlers.onDone).toHaveBeenCalledWith(
      expect.objectContaining({ message: expect.objectContaining({ content: "你好" }) }),
    );
    expect(handlers.onError).toHaveBeenCalledWith({
      code: "chat_timeout",
      message: "timed out",
    });
  });

  it("returns false when the stream ends without done or error", async () => {
    const response = streamResponse([`event: delta\ndata: {"text":"半"}\n\n`]);
    const onDelta = vi.fn();

    await expect(consumeChatStream(response, { onDelta })).resolves.toBe(false);
    expect(onDelta).toHaveBeenCalledWith("半");
  });

  it("returns true when done or error terminates the stream", async () => {
    const doneResponse = streamResponse([
      `event: done\ndata: {"message":{"id":2,"role":"assistant","content":"ok"}}\n\n`,
    ]);
    const errorResponse = streamResponse([
      `event: error\ndata: {"code":"chat_error","message":"failed"}\n\n`,
    ]);

    await expect(consumeChatStream(doneResponse, {})).resolves.toBe(true);
    await expect(consumeChatStream(errorResponse, {})).resolves.toBe(true);
  });
});
