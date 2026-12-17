import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { listTasks } from "../../src/api/endpoints";
import type { TaskSummary } from "../../src/api/types";
import { useTaskList } from "../../src/hooks/useTaskList";

vi.mock("../../src/api/endpoints", () => ({
  listTasks: vi.fn(),
}));

function summary(id: string): TaskSummary {
  return {
    id,
    title: id,
    status: "pending",
    updatedAt: "2026-01-01T00:00:00+00:00",
    latestRunStatus: null,
  };
}

describe("useTaskList", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("loads tasks and clears the error after a successful refresh", async () => {
    vi.mocked(listTasks)
      .mockRejectedValueOnce(new Error("network down"))
      .mockResolvedValueOnce([summary("t1")]);
    const { result } = renderHook(() => useTaskList());

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe("network down");
    expect(result.current.tasks).toEqual([]);

    await act(async () => {
      await result.current.refresh();
    });
    await waitFor(() => expect(result.current.tasks.map((task) => task.id)).toEqual(["t1"]));
    expect(result.current.error).toBeNull();
  });

  it("coalesces refresh requests made while a load is in flight", async () => {
    let resolveFirst!: (value: TaskSummary[]) => void;
    const first = new Promise<TaskSummary[]>((resolve) => {
      resolveFirst = resolve;
    });
    vi.mocked(listTasks)
      .mockReturnValueOnce(first)
      .mockResolvedValueOnce([summary("t2")]);
    const { result } = renderHook(() => useTaskList());
    await waitFor(() => expect(listTasks).toHaveBeenCalledTimes(1));

    await act(async () => {
      void result.current.refresh();
      void result.current.refresh();
    });
    expect(listTasks).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFirst([]);
      await Promise.resolve();
    });
    await waitFor(() => expect(listTasks).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(result.current.tasks.map((task) => task.id)).toEqual(["t2"]));
  });
});
