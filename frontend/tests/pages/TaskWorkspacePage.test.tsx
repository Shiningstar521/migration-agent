import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import {
  cancelRun,
  confirmRun,
  fetchArtifactText,
  getModelSettings,
  getPreflight,
  getReviewSummary,
  getRun,
  getTask,
  listChatMessages,
  listEvents,
  pauseRun,
  resumeRun,
  startDraft,
  updateDraft,
} from "../../src/api/endpoints";
import type { TaskWorkspaceData } from "../../src/api/types";
import { TaskWorkspacePage } from "../../src/pages/TaskWorkspacePage";
import { ModelSettingsProvider } from "../../src/providers/ModelSettingsProvider";
import {
  modelSettingsResponse,
  mockMatchMedia,
  reviewSummary,
  SAMPLE_PLAN,
  taskResponse,
} from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getModelSettings: vi.fn(),
  getTask: vi.fn(),
  getRun: vi.fn(),
  listEvents: vi.fn(),
  listRawEvents: vi.fn(),
  getReviewSummary: vi.fn(),
  listChatMessages: vi.fn(),
  startDraft: vi.fn(),
  updateDraft: vi.fn(),
  pauseRun: vi.fn(),
  resumeRun: vi.fn(),
  confirmRun: vi.fn(),
  cancelRun: vi.fn(),
  getPreflight: vi.fn(),
  fetchArtifactText: vi.fn(),
  fetchArtifactBlob: vi.fn(),
}));

vi.mock("../../src/api/events", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/api/events")>();
  return {
    ...actual,
    consumeRunEventStream: vi.fn(() => new Promise<void>(() => undefined)),
    consumeChatStream: vi.fn(async () => undefined),
  };
});

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname + location.search}</div>;
}

function renderWorkspace(entry = "/app/tasks/t1") {
  return render(
    <ModelSettingsProvider>
      <MemoryRouter initialEntries={[entry]}>
        <LocationProbe />
        <Routes>
          <Route path="/app/tasks/:taskId" element={<TaskWorkspacePage />} />
          <Route path="/app/tasks/:taskId/review" element={<div>review-route</div>} />
          <Route path="/app/tasks/new" element={<div>new-task-route</div>} />
          <Route path="/app/settings/model" element={<div>model-settings-route</div>} />
        </Routes>
      </MemoryRouter>
    </ModelSettingsProvider>,
  );
}

function locationText(): string {
  return screen.getByTestId("location").textContent ?? "";
}

function setupTask(
  task: Parameters<typeof taskResponse>[0],
  runs: Parameters<typeof taskResponse>[1],
): TaskWorkspaceData {
  const data = taskResponse({ id: "t1", ...task }, runs);
  vi.mocked(getTask).mockResolvedValue(data);
  const byId = new Map(data.runs.map((run) => [run.id, run]));
  vi.mocked(getRun).mockImplementation(async (runId: string) => {
    const found = byId.get(runId);
    if (!found) {
      throw new ApiClientError(404, "not_found", "not found");
    }
    return found;
  });
  return data;
}

describe("TaskWorkspacePage", () => {
  beforeEach(() => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(listEvents).mockResolvedValue([]);
    vi.mocked(listChatMessages).mockResolvedValue({
      messages: [],
      limit: 50,
      before_id: null,
      has_more: false,
    });
    vi.mocked(getReviewSummary).mockResolvedValue(reviewSummary());
    vi.mocked(getPreflight).mockResolvedValue(null);
    vi.mocked(startDraft).mockResolvedValue({
      run_id: "r2",
      task_id: "t1",
      thread_id: "thread-2",
      status: "queued",
      enqueued: "start",
    });
    vi.mocked(resumeRun).mockResolvedValue({
      run_id: "r1",
      task_id: "t1",
      thread_id: "thread-1",
      status: "queued",
      enqueued: "resume",
    });
    vi.mocked(confirmRun).mockResolvedValue({
      run_id: "r1",
      task_id: "t1",
      thread_id: "thread-1",
      status: "queued",
      enqueued: "resume",
    });
    vi.mocked(pauseRun).mockResolvedValue({
      run_id: "r1",
      task_id: "t1",
      status: "running",
      pause_requested: true,
    });
    vi.mocked(cancelRun).mockResolvedValue({ run_id: "r1", task_id: "t1", cancelled: true });
    vi.mocked(updateDraft).mockResolvedValue({
      id: "t1",
      status: "pending",
      title: "t",
      description: null,
      source_path: "/s",
      source_commit: null,
      acceptance_path: "/a",
      target_project: null,
      validation_mode: "host",
      image: "img",
      workspace_root: "/w",
      scope_include: [],
      scope_exclude: [],
      core_files: [],
      budget: {},
      run_config: {},
      created_at: null,
      updated_at: null,
    });
    vi.mocked(fetchArtifactText).mockRejectedValue(
      new ApiClientError(404, "not_found", "artifact not found"),
    );
  });

  afterEach(() => {
    vi.clearAllMocks();
    mockMatchMedia(false);
  });

  it("starts a draft: patches description first, starts the task and shows queued", async () => {
    const draft = setupTask({ status: "pending" }, []);
    const queued = taskResponse(
      { id: "t1", status: "queued" },
      [{ id: "r2", status: "queued" }],
    );
    vi.mocked(getTask).mockResolvedValueOnce(draft).mockResolvedValueOnce(queued);
    vi.mocked(getRun).mockResolvedValue(queued.runs[0]);
    const user = userEvent.setup();
    renderWorkspace();
    expect(await screen.findByText("这个任务要做什么？")).toBeInTheDocument();
    await user.type(screen.getByPlaceholderText(/向 Agent 咨询这个迁移/), "补充说明");
    await user.click(screen.getByRole("button", { name: /开始任务/ }));
    await waitFor(() =>
      expect(updateDraft).toHaveBeenCalledWith("t1", { description: "补充说明" }),
    );
    expect(startDraft).toHaveBeenCalledWith("t1");
    expect(await screen.findByText("运行排队中…")).toBeInTheDocument();
  });

  it("appends a supplementary note without replacing the existing description", async () => {
    const draft = setupTask({ status: "pending", description: "原有说明" }, []);
    const queued = taskResponse(
      { id: "t1", status: "queued" },
      [{ id: "r2", status: "queued" }],
    );
    vi.mocked(getTask).mockResolvedValueOnce(draft).mockResolvedValueOnce(queued);
    vi.mocked(getRun).mockResolvedValue(queued.runs[0]);
    const user = userEvent.setup();
    renderWorkspace();
    expect(await screen.findByText("原有说明")).toBeInTheDocument();
    await user.type(screen.getByPlaceholderText(/向 Agent 咨询这个迁移/), "补充说明");
    await user.click(screen.getByRole("button", { name: /开始任务/ }));
    await waitFor(() =>
      expect(updateDraft).toHaveBeenCalledWith("t1", {
        description: "原有说明\n\n补充说明",
      }),
    );
    expect(startDraft).toHaveBeenCalledWith("t1");
    expect(await screen.findByText("运行排队中…")).toBeInTheDocument();
  });

  it("shows the backend validation environment reason when starting a draft fails", async () => {
    setupTask({ status: "pending" }, []);
    vi.mocked(startDraft).mockRejectedValue(
      new ApiClientError(
        409,
        "validation_environment_unavailable",
        "Docker image 'migration-agent-runner:py312' is not available locally",
      ),
    );
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: /开始任务/ }));
    expect(
      await screen.findByText(
        "验证环境不可用：Docker image 'migration-agent-runner:py312' is not available locally",
      ),
    ).toBeInTheDocument();
    expect(startDraft).toHaveBeenCalledWith("t1");
  });

  it("shows the task-level model override in the composer badge", async () => {
    setupTask(
      {
        status: "pending",
        run_config: {
          schema_version: 1,
          timeout_seconds: 300,
          max_context_files: 12,
          max_context_bytes: 40000,
          model_name: "custom-model",
        },
      },
      [],
    );
    renderWorkspace();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "当前模型与切换" })).toHaveTextContent(
        "custom-model",
      ),
    );
  });

  it("shows 未配置模型 and navigates to settings when clicked", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({ configured: false, source: "none", apiKeyHint: "" }),
    );
    setupTask({ status: "pending" }, []);
    const user = userEvent.setup();
    renderWorkspace();
    const badge = await screen.findByRole("button", { name: "当前模型与切换" });
    expect(badge).toHaveTextContent("未配置模型");
    await user.click(badge);
    expect(await screen.findByText("model-settings-route")).toBeInTheDocument();
  });

  it("requests pause and shows 暂停中 disabled after pause_requested", async () => {
    const data = setupTask({ status: "running" }, [{ status: "running" }]);
    const pausedRequested = taskResponse(
      { id: "t1", status: "running" },
      [{ status: "running", pause_requested: true }],
    ).runs[0];
    vi.mocked(getRun)
      .mockResolvedValueOnce(data.runs[0])
      .mockResolvedValue(pausedRequested);
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: /暂停任务/ }));
    await waitFor(() => expect(pauseRun).toHaveBeenCalledWith("r1"));
    const pausing = await screen.findByRole("button", { name: /暂停中…/ });
    expect(pausing).toBeDisabled();
  });

  it("resumes paused runs and shows model_not_configured with a settings shortcut", async () => {
    setupTask({ status: "paused" }, [{ status: "paused", stop_reason: "paused" }]);
    vi.mocked(resumeRun).mockRejectedValue(
      new ApiClientError(409, "model_not_configured", "model settings are not configured"),
    );
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    const buttons = await screen.findAllByRole("button", { name: "继续任务" });
    await user.click(buttons[0]);
    expect(await screen.findByText("模型未配置，请先完成模型设置")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /去设置模型/ }));
    expect(await screen.findByText("model-settings-route")).toBeInTheDocument();
  });

  it("shows preflight errors when paused resume returns preflight_failed", async () => {
    setupTask({ status: "paused" }, [{ status: "paused", stop_reason: "paused" }]);
    vi.mocked(resumeRun).mockRejectedValue(
      new ApiClientError(409, "preflight_failed", "resume preflight failed"),
    );
    vi.mocked(getPreflight).mockResolvedValue({
      schema_version: 1,
      run_id: "r1",
      task_id: "t1",
      status: "paused",
      resumable: false,
      required_action: "none",
      checks: [],
      errors: ["workspace"],
      repair_actions: [],
      graph: null,
    });
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    const buttons = await screen.findAllByRole("button", { name: "继续任务" });
    await user.click(buttons[0]);
    expect(
      await screen.findByText(/恢复前检查未通过：任务工作区缺失或无效/),
    ).toBeInTheDocument();
    expect(getPreflight).toHaveBeenCalledWith("r1");
  });

  it("maps paused_recoverable reason detail into Chinese", async () => {
    setupTask({ status: "paused" }, [{ status: "paused", stop_reason: "paused" }]);
    vi.mocked(resumeRun).mockRejectedValue(
      new ApiClientError(409, "preflight_failed", "resume preflight failed"),
    );
    vi.mocked(getPreflight).mockResolvedValue({
      schema_version: 1,
      run_id: "r1",
      task_id: "t1",
      status: "paused",
      resumable: false,
      required_action: "none",
      checks: [
        {
          name: "paused_recoverable",
          ok: false,
          detail: { action: null, reason: "graph_checkpoint_missing" },
        },
      ],
      errors: ["paused_recoverable"],
      repair_actions: [],
      graph: null,
    });
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    const buttons = await screen.findAllByRole("button", { name: "继续任务" });
    await user.click(buttons[0]);
    expect(
      (await screen.findAllByText(/暂停状态无法恢复：图检查点缺失/)).length,
    ).toBeGreaterThan(0);
  });

  it("does not report a false action error when only the review refresh fails", async () => {
    const data = setupTask(
      { status: "awaiting_confirmation" },
      [{ status: "awaiting_confirmation", plan: SAMPLE_PLAN }],
    );
    const queued = taskResponse({ id: "t1", status: "queued" }, [{ status: "queued" }]);
    vi.mocked(getRun)
      .mockResolvedValueOnce(data.runs[0])
      .mockResolvedValue(queued.runs[0]);
    vi.mocked(getReviewSummary).mockRejectedValue(new Error("review endpoint failed"));
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: "批准并执行" }));
    await waitFor(() => expect(confirmRun).toHaveBeenCalledWith("r1", true));
    expect(await screen.findByText("运行排队中…")).toBeInTheDocument();
    expect(screen.queryByText("批准计划失败")).not.toBeInTheDocument();
    expect(screen.queryByText("review endpoint failed")).not.toBeInTheDocument();
  });

  it("shows a page error when run loading fails and keeps new-task action usable", async () => {
    const data = taskResponse(
      { id: "t1", status: "queued" },
      [{ id: "r1", status: "queued" }],
    );
    vi.mocked(getTask).mockResolvedValue(data);
    vi.mocked(getRun).mockRejectedValue(new Error("run load failed"));
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    expect(await screen.findByText("run load failed")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /pydantic-demo 迁移/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "新建任务" }));
    await waitFor(() =>
      expect(locationText()).toBe("/app/tasks/new?from=t1"),
    );
  });

  it("resumes interrupted runs with 恢复任务", async () => {
    setupTask(
      { status: "interrupted" },
      [{ status: "interrupted", stop_reason: "lease_expired" }],
    );
    const queued = taskResponse({ id: "t1", status: "queued" }, [{ status: "queued" }]);
    vi.mocked(getRun).mockResolvedValueOnce(
      taskResponse({ id: "t1", status: "interrupted" }, [{ status: "interrupted" }]).runs[0],
    ).mockResolvedValue(queued.runs[0]);
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: /恢复任务/ }));
    await waitFor(() => expect(resumeRun).toHaveBeenCalledWith("r1"));
    expect(await screen.findByText("运行排队中…")).toBeInTheDocument();
  });

  it("approves and rejects plans via confirm", async () => {
    setupTask(
      { status: "awaiting_confirmation" },
      [{ status: "awaiting_confirmation", plan: SAMPLE_PLAN }],
    );
    const user = userEvent.setup();
    const first = renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: "批准并执行" }));
    await waitFor(() => expect(confirmRun).toHaveBeenCalledWith("r1", true));
    first.unmount();

    setupTask(
      { status: "awaiting_confirmation" },
      [{ status: "awaiting_confirmation", plan: SAMPLE_PLAN }],
    );
    renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: "拒绝计划" }));
    await waitFor(() => expect(confirmRun).toHaveBeenCalledWith("r1", false));
  });

  it("shows completed metrics from the review summary and syncs ?review=1", async () => {
    setupTask({ status: "succeeded" }, [{ status: "succeeded", source_unchanged: true }]);
    vi.mocked(getReviewSummary).mockResolvedValue(
      reviewSummary({
        changed_files: [
          { path: "a.py", additions: 3, deletions: 1 },
          { path: "b.py", additions: 2, deletions: 0 },
        ],
        total_additions: 5,
        total_deletions: 1,
      }),
    );
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    expect(await screen.findByText("任务已完成")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("2 个")).toBeInTheDocument());
    expect(screen.getByText("+5")).toBeInTheDocument();
    expect(screen.getByText("-1")).toBeInTheDocument();
    expect(screen.getAllByText("验收通过").length).toBeGreaterThan(0);

    await user.click(screen.getAllByRole("button", { name: /查看结果审查/ })[0]);
    await waitFor(() => expect(locationText()).toBe("/app/tasks/t1?run=r1&review=1"));
    const close = await screen.findByRole("button", { name: "关闭结果审查" });
    await user.click(close);
    await waitFor(() => expect(locationText()).toBe("/app/tasks/t1?run=r1"));
  });

  it("selects ?run= and falls back to latest with an inline notice when missing", async () => {
    setupTask({ status: "succeeded" }, [
      { id: "r1", status: "succeeded", finished_at: "2026-01-01T00:10:00Z" },
      { id: "r2", status: "paused", attempt: 2, stop_reason: "paused" },
    ]);
    vi.mocked(getRun).mockImplementation(async (runId: string) =>
      runId === "r1"
        ? taskResponse({ id: "t1", status: "succeeded" }, [{ id: "r1", status: "succeeded" }]).runs[0]
        : taskResponse({ id: "t1", status: "paused" }, [{ id: "r2", status: "paused", stop_reason: "paused" }]).runs[0],
    );
    const first = renderWorkspace("/app/tasks/t1?run=r1");
    expect(await screen.findByText("任务已完成")).toBeInTheDocument();
    first.unmount();

    renderWorkspace("/app/tasks/t1?run=missing");
    expect(await screen.findByText("指定的运行记录不存在，已显示最新运行。")).toBeInTheDocument();
    expect(await screen.findByText("任务已暂停")).toBeInTheDocument();
  });

  it("navigates to the full review page on narrow screens", async () => {
    mockMatchMedia(true);
    setupTask({ status: "succeeded" }, [{ status: "succeeded" }]);
    const user = userEvent.setup();
    renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: /查看结果审查/ }));
    expect(await screen.findByText("review-route")).toBeInTheDocument();
    expect(locationText()).toBe("/app/tasks/t1/review?run=r1");
  });

  it("auto-redirects ?review=1 to the review page on narrow screens", async () => {
    mockMatchMedia(true);
    setupTask({ status: "succeeded" }, [{ status: "succeeded" }]);
    renderWorkspace("/app/tasks/t1?run=r1&review=1");
    expect(await screen.findByText("review-route")).toBeInTheDocument();
    expect(locationText()).toBe("/app/tasks/t1/review?run=r1");
  });

  it("navigates to the retry form from budget exhaustion and supports cancel", async () => {
    setupTask(
      { status: "failed" },
      [
        {
          status: "failed",
          stop_reason: "model_call_limit",
          error_code: "budget_exhausted",
          error_message: "预算耗尽",
        },
      ],
    );
    vi.mocked(getReviewSummary).mockResolvedValue(
      reviewSummary({
        status: "failed",
        changed_files: [{ path: "a.py", additions: 1, deletions: 0 }],
        total_additions: 1,
        total_deletions: 0,
      }),
    );
    const user = userEvent.setup();
    const first = renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: /提高预算并重试/ }));
    await waitFor(() =>
      expect(locationText()).toBe("/app/tasks/new?from=t1&retryReason=model_call_limit"),
    );
    expect(await screen.findByText("new-task-route")).toBeInTheDocument();
    first.unmount();

    setupTask({ status: "paused" }, [{ status: "paused", stop_reason: "paused" }]);
    renderWorkspace("/app/tasks/t1?run=r1");
    await user.click(await screen.findByRole("button", { name: /取消任务/ }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "确认取消" }));
    await waitFor(() => expect(cancelRun).toHaveBeenCalledWith("r1"));
  });

  it("clears previous task run state when switching tasks and shows the load error", async () => {
    mockMatchMedia(false);
    setupTask({ status: "succeeded" }, [{ status: "succeeded" }]);
    vi.mocked(getTask).mockImplementation(async (taskId: string) => {
      if (taskId === "t1") {
        return taskResponse({ id: "t1", status: "succeeded" }, [{ id: "r1", status: "succeeded" }]);
      }
      throw new Error("task two failed");
    });
    render(
      <ModelSettingsProvider>
        <MemoryRouter initialEntries={["/app/tasks/t1"]}>
          <LocationProbe />
          <Link to="/app/tasks/t2">go-t2</Link>
          <Routes>
            <Route path="/app/tasks/:taskId" element={<TaskWorkspacePage />} />
          </Routes>
        </MemoryRouter>
      </ModelSettingsProvider>,
    );
    expect(await screen.findByText("任务已完成")).toBeInTheDocument();
    fireEvent.click(screen.getByText("go-t2"));
    expect(await screen.findByText("task two failed")).toBeInTheDocument();
    expect(screen.queryByText("任务已完成")).not.toBeInTheDocument();
  });

  it("shows the edit-blocked notice passed from the edit route", async () => {
    mockMatchMedia(false);
    setupTask({ status: "succeeded" }, [{ status: "succeeded" }]);
    render(
      <ModelSettingsProvider>
        <MemoryRouter
          initialEntries={[
            { pathname: "/app/tasks/t1", state: { editBlockedNotice: "该任务已开始或已完成，无法编辑" } },
          ]}
        >
          <Routes>
            <Route path="/app/tasks/:taskId" element={<TaskWorkspacePage />} />
          </Routes>
        </MemoryRouter>
      </ModelSettingsProvider>,
    );
    expect(await screen.findByText("该任务已开始或已完成，无法编辑")).toBeInTheDocument();
  });
});
