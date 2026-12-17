import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getReviewSummary, getRun, getTask, listEvents } from "../../src/api/endpoints";
import type { TaskEvent } from "../../src/api/types";
import { useTaskRunData } from "../../src/hooks/useTaskRunData";
import { reviewSummary, taskResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getReviewSummary: vi.fn(),
  getRun: vi.fn(),
  getTask: vi.fn(),
  listEvents: vi.fn(),
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

function event(id: number): TaskEvent {
  return {
    id,
    type: "run_created",
    at: "2026-01-01T00:00:00+00:00",
    summary: "",
    payload: {},
  };
}

describe("useTaskRunData", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("discards a stale reload from the previous task", async () => {
    const t1Data = taskResponse({ id: "t1", title: "任务一" }, []);
    const t2Data = taskResponse({ id: "t2", title: "任务二" }, []);
    vi.mocked(getTask).mockResolvedValueOnce(t1Data).mockResolvedValueOnce(t2Data);
    vi.mocked(listEvents).mockResolvedValue([]);
    vi.mocked(getReviewSummary).mockResolvedValue(reviewSummary());

    const { result, rerender } = renderHook(
      ({ taskId }: { taskId: string }) => useTaskRunData(taskId, null),
      { initialProps: { taskId: "t1" } },
    );
    await waitFor(() => expect(result.current.task?.id).toBe("t1"));
    const staleReload = result.current.reloadLatest;

    rerender({ taskId: "t2" });
    await waitFor(() => expect(result.current.task?.id).toBe("t2"));
    expect(result.current.loading).toBe(false);

    const lateT1 = deferred<ReturnType<typeof taskResponse>>();
    vi.mocked(getTask).mockReturnValueOnce(lateT1.promise);
    let stalePromise: Promise<void>;
    act(() => {
      stalePromise = staleReload();
    });
    await act(async () => {
      lateT1.resolve(t1Data);
      await stalePromise!;
    });

    expect(getTask).toHaveBeenCalledTimes(2);
    expect(result.current.task?.id).toBe("t2");
    expect(result.current.loading).toBe(false);
  });

  it("merges reloaded events with streamed events", async () => {
    const data = taskResponse({ id: "t1" }, [{ id: "r1", status: "running" }]);
    vi.mocked(getTask).mockResolvedValue(data);
    vi.mocked(getRun).mockResolvedValue(data.runs[0]);
    vi.mocked(listEvents).mockResolvedValueOnce([event(1)]).mockResolvedValue([event(1)]);
    vi.mocked(getReviewSummary).mockResolvedValue(reviewSummary());

    const { result } = renderHook(() => useTaskRunData("t1", "r1"));
    await waitFor(() => expect(result.current.events.map((item) => item.id)).toEqual([1]));

    act(() => {
      result.current.handleStreamEvent(event(2));
    });
    await act(async () => {
      await result.current.reloadLatest();
    });

    expect(result.current.events.map((item) => item.id)).toEqual([1, 2]);
  });

  it("exposes a retryable review error and clears it after a successful retry", async () => {
    const data = taskResponse({ id: "t1" }, [{ id: "r1", status: "succeeded" }]);
    vi.mocked(getTask).mockResolvedValue(data);
    vi.mocked(getRun).mockResolvedValue(data.runs[0]);
    vi.mocked(listEvents).mockResolvedValue([]);
    vi.mocked(getReviewSummary)
      .mockRejectedValueOnce(new Error("review endpoint failed"))
      .mockResolvedValueOnce(reviewSummary());

    const { result } = renderHook(() => useTaskRunData("t1", "r1"));
    await waitFor(() => expect(result.current.reviewError).toBe("review endpoint failed"));
    expect(result.current.review).toBeNull();

    act(() => {
      result.current.refreshRun();
    });
    await waitFor(() => expect(result.current.review).not.toBeNull());
    expect(result.current.reviewError).toBeNull();
  });
});
