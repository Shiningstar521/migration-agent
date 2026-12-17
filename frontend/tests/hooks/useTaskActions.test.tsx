import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import { confirmRun, getPreflight, startDraft, updateDraft } from "../../src/api/endpoints";
import { useTaskActions } from "../../src/hooks/useTaskActions";
import { taskModel, taskResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  cancelRun: vi.fn(),
  confirmRun: vi.fn(),
  getPreflight: vi.fn(),
  pauseRun: vi.fn(),
  resumeRun: vi.fn(),
  startDraft: vi.fn(),
  topupBudget: vi.fn(),
  updateDraft: vi.fn(),
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe("useTaskActions", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("does not reload or report success when the task changes mid-start", async () => {
    vi.mocked(updateDraft).mockResolvedValue(taskModel({ id: "t1" }));
    const pending = deferred<Awaited<ReturnType<typeof startDraft>>>();
    vi.mocked(startDraft).mockReturnValue(pending.promise);
    const reloadFirst = vi.fn(async () => {});
    const reloadSecond = vi.fn(async () => {});

    const { result, rerender } = renderHook(
      ({ taskId, reloadLatest }: { taskId: string; reloadLatest: () => Promise<void> }) =>
        useTaskActions({
          task: taskResponse({ id: taskId }, []).task,
          run: null,
          runId: null,
          refreshRunById: async () => {},
          reloadLatest,
        }),
      { initialProps: { taskId: "t1", reloadLatest: reloadFirst } },
    );

    let startedPromise!: Promise<boolean>;
    act(() => {
      startedPromise = result.current.startDraft("补充说明");
    });
    await waitFor(() => expect(updateDraft).toHaveBeenCalledWith("t1", { description: "补充说明" }));
    await waitFor(() => expect(startDraft).toHaveBeenCalledWith("t1"));

    rerender({ taskId: "t2", reloadLatest: reloadSecond });
    await act(async () => {
      pending.resolve({
        run_id: "r1",
        task_id: "t1",
        thread_id: "thread-1",
        status: "queued",
        enqueued: "start",
      });
      await startedPromise;
    });

    expect(await startedPromise).toBe(false);
    expect(reloadFirst).not.toHaveBeenCalled();
    expect(reloadSecond).not.toHaveBeenCalled();
  });

  it("translates approve preflight_failed details into actionable messages", async () => {
    vi.mocked(confirmRun).mockRejectedValue(
      new ApiClientError(409, "preflight_failed", "approve preflight failed"),
    );
    vi.mocked(getPreflight).mockResolvedValue({
      schema_version: 1,
      run_id: "r1",
      task_id: "t1",
      status: "awaiting_confirmation",
      resumable: false,
      required_action: "failed",
      checks: [
        { name: "workspace", ok: false },
        { name: "start_checkpoint", ok: false },
      ],
      errors: ["workspace", "start_checkpoint"],
      repair_actions: [],
      graph: null,
    });
    const data = taskResponse({ id: "t1", status: "awaiting_confirmation" }, [
      { id: "r1", status: "awaiting_confirmation" },
    ]);
    const refreshRunById = vi.fn(async () => {});
    const onTasksChanged = vi.fn();
    const { result } = renderHook(() =>
      useTaskActions({
        task: data.task,
        run: data.runs[0],
        runId: "r1",
        onTasksChanged,
        refreshRunById,
        reloadLatest: async () => {},
      }),
    );

    act(() => {
      result.current.approve();
    });

    await waitFor(() => expect(result.current.actionError?.code).toBe("preflight_failed"));
    expect(result.current.actionError?.message).toBe(
      "计划批准前检查未通过：任务工作区缺失或无效；起始检查点缺失或与工作区不一致",
    );
    expect(result.current.actionError?.details).toEqual([
      "任务工作区缺失或无效",
      "起始检查点缺失或与工作区不一致",
    ]);
    expect(getPreflight).toHaveBeenCalledWith("r1");
    expect(refreshRunById).toHaveBeenCalledWith("r1");
    expect(onTasksChanged).not.toHaveBeenCalled();
  });
});
