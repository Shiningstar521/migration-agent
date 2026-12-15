import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { consumeRunEventStream } from "../../src/api/events";
import type { RunEventStreamOptions } from "../../src/api/events";
import { useRunEventStream } from "../../src/hooks/useRunEventStream";

vi.mock("../../src/api/events", () => ({
  consumeRunEventStream: vi.fn(),
}));

const mockedConsume = vi.mocked(consumeRunEventStream);

function options(overrides: Partial<Parameters<typeof useRunEventStream>[0]> = {}) {
  return {
    runId: "r1",
    cursor: 0,
    active: false,
    onEvent: vi.fn(),
    onRun: vi.fn(),
    getRunStatus: vi.fn().mockResolvedValue({ id: "r1", status: "running" }),
    fetchEvents: vi.fn().mockResolvedValue([]),
    ...overrides,
  };
}

function callOptions(index: number): RunEventStreamOptions {
  return mockedConsume.mock.calls[index][0] as RunEventStreamOptions;
}

describe("useRunEventStream", () => {
  beforeEach(() => {
    mockedConsume.mockReset();
    mockedConsume.mockImplementation(() => new Promise(() => {}));
  });

  it("does not start while inactive", () => {
    renderHook(() => useRunEventStream(options({ active: false })));
    expect(mockedConsume).not.toHaveBeenCalled();
  });

  it("starts when active, aborts on unmount and restarts with the newest cursor", async () => {
    const initial = options({ active: true, cursor: 0 });
    const { result, rerender, unmount } = renderHook(
      (props: ReturnType<typeof options>) => useRunEventStream(props),
      { initialProps: initial },
    );

    await waitFor(() => {
      expect(mockedConsume).toHaveBeenCalledTimes(1);
    });
    expect(callOptions(0).initialAfterId).toBe(0);

    rerender(options({ active: true, cursor: 5 }));
    act(() => {
      result.current.restart();
    });

    await waitFor(() => {
      expect(mockedConsume).toHaveBeenCalledTimes(2);
    });
    expect(callOptions(1).initialAfterId).toBe(5);
    expect(callOptions(0).signal.aborted).toBe(true);

    unmount();
    expect(callOptions(1).signal.aborted).toBe(true);
  });
});
