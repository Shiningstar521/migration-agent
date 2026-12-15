import { describe, expect, it, vi } from "vitest";

import {
  consumeRunEventStream,
  isStreamTerminal,
  parseSseBuffer,
} from "../../src/api/events";
import type { EventModel, RunDetail } from "../../src/api/types";

function streamResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

const run = (status: string) => ({ id: "r1", status }) as RunDetail;
const event = (id: number) =>
  ({ id, type: `evt_${id}`, payload: {}, created_at: null }) as EventModel;

it("parses frames split across chunks and ignores heartbeat comments", () => {
  const first = parseSseBuffer(
    ': keep-alive\n\nid: 1\nevent: run_claimed\ndata: {"id":1}\n',
  );
  expect(first.frames).toHaveLength(0);
  const second = parseSseBuffer(`${first.rest}\n`);
  expect(second.frames).toHaveLength(1);
  expect(second.frames[0].event).toBe("run_claimed");
  expect(second.rest).toBe("");
});

it("parses CRLF separators and multi-line data", () => {
  const parsed = parseSseBuffer('id: 3\r\nevent: note\r\ndata: line 1\r\ndata: line 2\r\n\r\n');
  expect(parsed.frames).toEqual([{ id: 3, event: "note", data: "line 1\nline 2" }]);
});

it("reconnects with Last-Event-ID and backfills missed events", async () => {
  const onEvent = vi.fn();
  const onStatus = vi.fn();
  const fetchImpl = vi
    .fn()
    .mockResolvedValueOnce(
      streamResponse([
        'id: 1\nevent: a\ndata: {"id":1,"type":"a","payload":{},"created_at":null}\n\n',
      ]),
    )
    .mockResolvedValueOnce(streamResponse([]));
  const getRunStatus = vi
    .fn()
    .mockResolvedValueOnce(run("running"))
    .mockResolvedValueOnce(run("succeeded"));
  const fetchEvents = vi
    .fn()
    .mockResolvedValueOnce([])
    .mockResolvedValueOnce([event(2)]);
  const controller = new AbortController();

  await consumeRunEventStream({
    runId: "r1",
    initialAfterId: 0,
    signal: controller.signal,
    onEvent,
    onStatus,
    getRunStatus,
    fetchEvents,
    fetchImpl: fetchImpl as unknown as typeof fetch,
    sleep: async () => {},
  });

  expect(onEvent.mock.calls.map(([item]) => item.id)).toEqual([1, 2]);
  const secondHeaders = new Headers(
    (fetchImpl.mock.calls[1][1] as RequestInit).headers,
  );
  expect(secondHeaders.get("Last-Event-ID")).toBe("2");
  expect(fetchEvents.mock.calls.map(([after]) => after)).toEqual([0, 1]);
  expect(onStatus).toHaveBeenLastCalledWith(
    expect.objectContaining({ status: "succeeded" }),
  );
});

it("stops without retrying on interrupted and terminal states", async () => {
  for (const status of ["interrupted", "succeeded", "failed", "cancelled"]) {
    const fetchImpl = vi.fn().mockResolvedValue(streamResponse([]));
    const controller = new AbortController();
    await consumeRunEventStream({
      runId: "r1",
      initialAfterId: 0,
      signal: controller.signal,
      onEvent: vi.fn(),
      onStatus: vi.fn(),
      getRunStatus: vi.fn().mockResolvedValue(run(status)),
      fetchEvents: vi.fn().mockResolvedValue([]),
      fetchImpl: fetchImpl as unknown as typeof fetch,
      sleep: async () => {},
    });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  }
  expect(isStreamTerminal("interrupted")).toBe(true);
  expect(isStreamTerminal("running")).toBe(false);
});

it("deduplicates repeated event ids and stops when aborted", async () => {
  const onEvent = vi.fn();
  const fetchImpl = vi.fn().mockResolvedValue(
    streamResponse([
      'id: 1\ndata: {"id":1,"type":"a","payload":{},"created_at":null}\n\n',
      'id: 1\ndata: {"id":1,"type":"a","payload":{},"created_at":null}\n\n',
    ]),
  );
  const controller = new AbortController();
  await consumeRunEventStream({
    runId: "r1",
    initialAfterId: 0,
    signal: controller.signal,
    onEvent,
    onStatus: vi.fn(),
    getRunStatus: vi.fn().mockResolvedValue(run("succeeded")),
    fetchEvents: vi.fn().mockResolvedValue([]),
    fetchImpl: fetchImpl as unknown as typeof fetch,
    sleep: async () => {},
  });
  expect(onEvent).toHaveBeenCalledTimes(1);

  const abortedFetch = vi.fn();
  controller.abort();
  await consumeRunEventStream({
    runId: "r1",
    initialAfterId: 0,
    signal: controller.signal,
    onEvent,
    onStatus: vi.fn(),
    getRunStatus: vi.fn().mockResolvedValue(run("running")),
    fetchEvents: vi.fn().mockResolvedValue([]),
    fetchImpl: abortedFetch as unknown as typeof fetch,
    sleep: async () => {},
  });
  expect(abortedFetch).not.toHaveBeenCalled();
});
