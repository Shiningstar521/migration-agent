import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import {
  confirmRun,
  getRun,
  getTask,
  listEvents,
} from "../../src/api/endpoints";
import type { RunDetail, RunListItem, TaskModel, TaskResponse } from "../../src/api/types";
import { TaskDetailPage, availableRunActions } from "../../src/pages/TaskDetailPage";

vi.mock("../../src/api/endpoints", () => ({
  getTask: vi.fn(),
  getRun: vi.fn(),
  listEvents: vi.fn(),
  confirmRun: vi.fn(),
  cancelRun: vi.fn(),
  resumeRun: vi.fn(),
}));

vi.mock("../../src/api/events", () => ({
  consumeRunEventStream: vi.fn(() => new Promise(() => {})),
}));

const mockedGetTask = vi.mocked(getTask);
const mockedGetRun = vi.mocked(getRun);
const mockedListEvents = vi.mocked(listEvents);
const mockedConfirmRun = vi.mocked(confirmRun);

function makeRun(overrides: Partial<RunDetail> = {}): RunDetail {
  return {
    id: "r1",
    task_id: "t1",
    status: "queued",
    stop_reason: null,
    thread_id: "th1",
    workspace_path: "/work/repo",
    start_checkpoint: null,
    result_checkpoint: null,
    plan: null,
    confirmation: null,
    confirmed_at: null,
    usage: null,
    recovery_attempts: 0,
    recovery_not_before: null,
    source_unchanged: null,
    error_code: null,
    error_message: null,
    created_at: "2026-12-15T10:00:00Z",
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

function makeRunListItem(run: RunDetail): RunListItem {
  return { ...run, attempt: 1 };
}

function makeTask(run: RunDetail, overrides: Partial<TaskModel> = {}): TaskModel {
  return {
    id: "t1",
    status: run.status,
    source_path: "/repo",
    source_commit: null,
    acceptance_path: "/contract.py",
    target_project: "/target",
    validation_mode: "host",
    image: "migration-agent-runner:py312",
    workspace_root: "/work",
    scope_include: [],
    scope_exclude: [],
    core_files: [],
    budget: {},
    run_config: {},
    created_at: "2026-12-15T10:00:00Z",
    updated_at: "2026-12-15T10:00:00Z",
    ...overrides,
  };
}

function makeTaskResponse(run: RunDetail): TaskResponse {
  return { task: makeTask(run), runs: [makeRunListItem(run)] };
}

function mockStatus(run: RunDetail) {
  return {
    run,
    task: {
      id: "t1",
      status: run.status,
      source_path: "/repo",
      acceptance_path: "/contract.py",
    },
    events: [],
    artifacts: [],
    preflight: null,
  };
}

function renderDetail(entry = "/tasks/t1") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/tasks/:taskId" element={<TaskDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("availableRunActions", () => {
  it.each([
    ["queued", { canConfirm: false, canCancel: true, canResume: true, isFailed: false }],
    [
      "awaiting_confirmation",
      { canConfirm: true, canCancel: true, canResume: false, isFailed: false },
    ],
    ["interrupted", { canConfirm: false, canCancel: true, canResume: true, isFailed: false }],
    ["failed", { canConfirm: false, canCancel: false, canResume: false, isFailed: true }],
  ])("maps %s", (status, expected) => {
    const run = makeRun({
      status: status as RunDetail["status"],
      plan: status === "awaiting_confirmation" ? { summary: "x" } : null,
    });
    expect(availableRunActions(run)).toEqual(expected);
  });

  it("handles null", () => {
    expect(availableRunActions(null)).toEqual({
      canConfirm: false,
      canCancel: false,
      canResume: false,
      isFailed: false,
    });
  });
});

describe("TaskDetailPage", () => {
  beforeEach(() => {
    mockedGetTask.mockReset();
    mockedGetRun.mockReset();
    mockedListEvents.mockReset();
    mockedConfirmRun.mockReset();
  });

  it("shows the plan and submits approval only once while busy", async () => {
    const run = makeRun({
      status: "awaiting_confirmation",
      plan: { summary: "迁移计划摘要" },
    });
    mockedGetTask.mockResolvedValue(makeTaskResponse(run));
    mockedGetRun.mockResolvedValue(mockStatus(run));
    mockedListEvents.mockResolvedValue({ events: [] });
    mockedConfirmRun.mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderDetail();

    expect(await screen.findByText("迁移计划摘要")).toBeInTheDocument();
    const approve = screen.getByRole("button", { name: "批准并执行" });
    await user.click(approve);
    const busyButton = await screen.findByRole("button", { name: "批准并执行" });
    expect(busyButton).toBeDisabled();
    await user.click(busyButton);
    expect(mockedConfirmRun).toHaveBeenCalledTimes(1);
    expect(mockedConfirmRun).toHaveBeenCalledWith("r1", true);
  });

  it("shows failure details and a prefilled new-task link without recovery actions", async () => {
    const run = makeRun({
      status: "failed",
      stop_reason: "max_model_calls",
      error_code: "budget_exhausted",
      error_message: "Model call budget exhausted",
    });
    mockedGetTask.mockResolvedValue(makeTaskResponse(run));
    mockedGetRun.mockResolvedValue(mockStatus(run));
    mockedListEvents.mockResolvedValue({ events: [] });
    renderDetail();

    expect(await screen.findByText("budget_exhausted")).toBeInTheDocument();
    expect(screen.getByText("max_model_calls")).toBeInTheDocument();
    expect(screen.getByText("Model call budget exhausted")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "新建任务（预填当前配置）" }),
    ).toHaveAttribute("href", "/tasks/new?from=t1");
    expect(screen.queryByRole("button", { name: "恢复运行" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "取消任务" })).not.toBeInTheDocument();
  });

  it("shows API conflict errors and refreshes status", async () => {
    const run = makeRun({
      status: "awaiting_confirmation",
      plan: { summary: "迁移计划摘要" },
    });
    mockedGetTask.mockResolvedValue(makeTaskResponse(run));
    mockedGetRun.mockResolvedValue(mockStatus(run));
    mockedListEvents.mockResolvedValue({ events: [] });
    mockedConfirmRun.mockRejectedValue(
      new ApiClientError(409, "run_not_awaiting_confirmation", "run is not awaiting confirmation"),
    );
    const user = userEvent.setup();
    renderDetail();

    await screen.findByText("迁移计划摘要");
    await user.click(screen.getByRole("button", { name: "批准并执行" }));
    expect(
      await screen.findByText("run is not awaiting confirmation"),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(mockedGetRun.mock.calls.length).toBeGreaterThanOrEqual(2);
    });
  });
});
