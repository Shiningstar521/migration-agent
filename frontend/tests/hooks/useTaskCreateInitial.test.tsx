import { renderHook, waitFor } from "@testing-library/react";
import type { NavigateFunction } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getTask } from "../../src/api/endpoints";
import { useTaskCreateInitial } from "../../src/hooks/useTaskCreateInitial";
import { taskResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getTask: vi.fn(),
}));

function navigateMock() {
  return vi.fn() as unknown as NavigateFunction;
}

describe("useTaskCreateInitial", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("loads an editable draft into the form", async () => {
    vi.mocked(getTask).mockResolvedValue(
      taskResponse(
        {
          id: "t1",
          title: "草稿任务",
          source_path: "/repo/source",
          acceptance_path: "/contracts/test_contract.py",
          status: "pending",
        },
        [],
      ),
    );
    const navigate = navigateMock();
    const { result } = renderHook(() =>
      useTaskCreateInitial({
        editing: true,
        taskId: "t1",
        fromId: null,
        hasRetryReason: false,
        retryReason: "",
        locationKey: "k1",
        navigate,
      }),
    );

    await waitFor(() => expect(result.current.loaded).toBe(true));
    expect(result.current.form.title).toBe("草稿任务");
    expect(result.current.form.source).toBe("/repo/source");
    expect(result.current.form.acceptance).toBe("/contracts/test_contract.py");
    expect(result.current.loadError).toBeNull();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("redirects away from editing a task that is no longer a draft", async () => {
    vi.mocked(getTask).mockResolvedValue(
      taskResponse({ id: "t1", status: "running" }, [{ id: "r1", status: "running" }]),
    );
    const navigate = navigateMock();
    const { result } = renderHook(() =>
      useTaskCreateInitial({
        editing: true,
        taskId: "t1",
        fromId: null,
        hasRetryReason: false,
        retryReason: "",
        locationKey: "k1",
        navigate,
      }),
    );

    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith("/app/tasks/t1", {
        replace: true,
        state: { editBlockedNotice: "该任务已开始或已完成，无法编辑" },
      }),
    );
    expect(result.current.loaded).toBe(false);
  });

  it("applies the budget retry adjustment when retrying a source task", async () => {
    vi.mocked(getTask).mockResolvedValue(
      taskResponse({ id: "t-source", title: "pydantic-demo 迁移", status: "failed" }, []),
    );
    const navigate = navigateMock();
    const { result } = renderHook(() =>
      useTaskCreateInitial({
        editing: false,
        fromId: "t-source",
        hasRetryReason: true,
        retryReason: "model_call_limit",
        locationKey: "k1",
        navigate,
      }),
    );

    await waitFor(() => expect(result.current.loaded).toBe(true));
    expect(result.current.form.title).toBe("pydantic-demo 迁移 · 重试");
    expect(result.current.form.budget.max_model_calls).toBe(60);
    expect(result.current.highlightField).toBe("max_model_calls");
    expect(result.current.advancedOpen).toBe(true);
    expect(result.current.notice?.tone).toBe("info");
    expect(result.current.notice?.message).toContain("模型调用上限");
  });

  it("ignores a missing source task when retrying from a deleted task", async () => {
    vi.mocked(getTask).mockRejectedValue(
      Object.assign(new Error("not found"), { status: 404 }),
    );
    const { result } = renderHook(() =>
      useTaskCreateInitial({
        editing: false,
        fromId: "missing",
        hasRetryReason: false,
        retryReason: "",
        locationKey: "k1",
        navigate: navigateMock(),
      }),
    );

    await waitFor(() => expect(result.current.loaded).toBe(true));
    expect(result.current.loadError).toBeNull();
    expect(result.current.form.source).toBe("");
  });
});
