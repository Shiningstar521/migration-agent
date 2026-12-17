import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { consumeRunEventStream } from "../../src/api/events";
import { getRun, listRawEvents } from "../../src/api/endpoints";
import { useRunEventStream } from "../../src/hooks/useRunEventStream";

vi.mock("../../src/api/events", () => ({
  consumeRunEventStream: vi.fn(),
}));

vi.mock("../../src/api/endpoints", () => ({
  getRun: vi.fn(),
  listRawEvents: vi.fn(),
}));

interface CapturedOptions {
  runId: string;
  initialAfterId: number;
  signal: AbortSignal;
  onEvent: (event: {
    id: number;
    type: string;
    payload: Record<string, unknown>;
    created_at: string | null;
  }) => void;
  onStatus?: () => void;
  getRunStatus: () => Promise<{ status: string }>;
  fetchEvents: (afterId: number) => Promise<unknown[]>;
}

function latestOptions(): CapturedOptions {
  const calls = vi.mocked(consumeRunEventStream).mock.calls;
  return calls[calls.length - 1][0] as unknown as CapturedOptions;
}

describe("useRunEventStream", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(consumeRunEventStream).mockResolvedValue(undefined);
    vi.mocked(getRun).mockResolvedValue({ status: "running" } as never);
    vi.mocked(listRawEvents).mockResolvedValue([]);
  });

  it("does not subscribe while inactive or without a run", () => {
    renderHook(() =>
      useRunEventStream({
        runId: "r1",
        initialCursor: 0,
        active: false,
        onEvent: vi.fn(),
      }),
    );
    renderHook(() =>
      useRunEventStream({
        runId: null,
        initialCursor: 0,
        active: true,
        onEvent: vi.fn(),
      }),
    );
    expect(consumeRunEventStream).not.toHaveBeenCalled();
  });

  it("maps streamed events, forwards status changes and keeps the cursor across pauses", async () => {
    const onEvent = vi.fn();
    const onClosed = vi.fn();
    const props = {
      runId: "r1",
      initialCursor: 5,
      active: true,
      onEvent,
      onClosed,
    };
    const { rerender, unmount } = renderHook((options) => useRunEventStream(options), {
      initialProps: props,
    });
    expect(consumeRunEventStream).toHaveBeenCalledTimes(1);
    const first = latestOptions();
    expect(first.runId).toBe("r1");
    expect(first.initialAfterId).toBe(5);
    expect(first.signal.aborted).toBe(false);

    first.onEvent({
      id: 7,
      type: "run_created",
      payload: { worker: "w1" },
      created_at: "2026-01-01T00:00:00Z",
    });
    expect(onEvent).toHaveBeenCalledTimes(1);
    expect(onEvent.mock.calls[0][0]).toMatchObject({
      id: 7,
      type: "run_created",
      at: "2026-01-01T00:00:00Z",
      payload: { worker: "w1" },
    });
    first.onStatus?.();
    expect(onClosed).toHaveBeenCalledTimes(1);

    await expect(first.getRunStatus()).resolves.toEqual({ status: "running" });
    await expect(first.fetchEvents(7)).resolves.toEqual([]);
    expect(getRun).toHaveBeenCalledWith("r1");
    expect(listRawEvents).toHaveBeenCalledWith("r1", 7, 500);

    rerender({ ...props, active: false });
    expect(first.signal.aborted).toBe(true);
    rerender({ ...props, active: true });
    await waitFor(() => expect(consumeRunEventStream).toHaveBeenCalledTimes(2));
    const resumed = latestOptions();
    expect(resumed.initialAfterId).toBe(7);
    expect(resumed.signal.aborted).toBe(false);

    rerender({ ...props, runId: "r2", initialCursor: 0 });
    await waitFor(() => expect(consumeRunEventStream).toHaveBeenCalledTimes(3));
    const switched = latestOptions();
    expect(switched.runId).toBe("r2");
    expect(switched.initialAfterId).toBe(0);

    const eventsBeforeUnmount = onEvent.mock.calls.length;
    unmount();
    expect(switched.signal.aborted).toBe(true);
    switched.onEvent({
      id: 9,
      type: "run_created",
      payload: {},
      created_at: null,
    });
    switched.onStatus?.();
    expect(onEvent).toHaveBeenCalledTimes(eventsBeforeUnmount);
    expect(onClosed).toHaveBeenCalledTimes(1);
  });
});
