import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useParams } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import { createTask, getTask } from "../../src/api/endpoints";
import { TaskCreatePage } from "../../src/pages/TaskCreatePage";

vi.mock("../../src/api/endpoints", () => ({
  createTask: vi.fn(),
  getTask: vi.fn(),
}));

const mockedCreateTask = vi.mocked(createTask);
const mockedGetTask = vi.mocked(getTask);

function DetailStub() {
  const { taskId } = useParams();
  return <div>task {taskId}</div>;
}

function renderPage(entry = "/tasks/new") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/tasks/new" element={<TaskCreatePage />} />
        <Route path="/tasks/:taskId" element={<DetailStub />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function fillRequired(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("来源仓库路径"), "/repo");
  await user.type(screen.getByLabelText("验收契约路径"), "/contract.py");
  const workspace = screen.getByLabelText("工作区根目录");
  await user.clear(workspace);
  await user.type(workspace, "/work");
}

describe("TaskCreatePage", () => {
  beforeEach(() => {
    mockedCreateTask.mockReset();
    mockedGetTask.mockReset();
  });

  it("submits a task with basic and advanced fields and navigates to detail", async () => {
    mockedCreateTask.mockResolvedValue({
      run_id: "run-1",
      task_id: "task-1",
      thread_id: "thread-1",
      status: "queued",
      enqueued: "start",
    });
    const user = userEvent.setup();
    renderPage();

    await fillRequired(user);
    await user.click(screen.getByText(/高级配置/));
    await user.type(screen.getByLabelText("模型名称（可选）"), "custom-model");
    await user.type(
      screen.getByLabelText("包含范围（每行一项）"),
      "pkg/**{enter}src/**",
    );
    await user.click(screen.getByRole("button", { name: "提交迁移任务" }));

    expect(await screen.findByText("task task-1")).toBeInTheDocument();
    expect(mockedCreateTask).toHaveBeenCalledTimes(1);
    expect(mockedCreateTask).toHaveBeenCalledWith(
      expect.objectContaining({
        source: "/repo",
        acceptance: "/contract.py",
        workspace_root: "/work",
        validation_mode: "host",
        model_name: "custom-model",
        scope_include: ["pkg/**", "src/**"],
        max_context_files: 12,
        max_context_bytes: 40000,
        budget: expect.objectContaining({
          max_model_calls: 12,
          max_tokens: 200000,
          max_seconds: 600,
        }),
      }),
    );
  });

  it("shows validation errors without submitting when required fields are empty", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole("button", { name: "提交迁移任务" }));

    expect(await screen.findByText("请填写来源仓库路径")).toBeInTheDocument();
    expect(mockedCreateTask).not.toHaveBeenCalled();
  });

  it("disables submit while pending and shows API errors", async () => {
    let rejectTask: (reason?: unknown) => void = () => {};
    mockedCreateTask.mockReturnValue(
      new Promise((_resolve, reject) => {
        rejectTask = reject;
      }),
    );
    const user = userEvent.setup();
    renderPage();
    await fillRequired(user);

    await user.click(screen.getByRole("button", { name: "提交迁移任务" }));
    const pendingButton = await screen.findByRole("button", { name: "正在入队…" });
    expect(pendingButton).toBeDisabled();
    await user.click(pendingButton);
    expect(mockedCreateTask).toHaveBeenCalledTimes(1);

    await act(async () => {
      rejectTask(
        new ApiClientError(422, "path_not_allowed", "source is outside the allowed roots"),
      );
    });
    expect(
      await screen.findByText("source is outside the allowed roots"),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "提交迁移任务" })).toBeEnabled();
    });
  });

  it("prefills the form from ?from=<task_id> without submitting", async () => {
    mockedGetTask.mockResolvedValue({
      task: {
        id: "t1",
        status: "failed",
        source_path: "/prefilled/source",
        source_commit: "abc123",
        acceptance_path: "/prefilled/contract.py",
        target_project: "/prefilled/target",
        validation_mode: "host",
        image: "custom/image:tag",
        workspace_root: "/prefilled/work",
        scope_include: ["pkg/**"],
        scope_exclude: [],
        core_files: [],
        budget: { max_model_calls: 7 },
        run_config: {
          timeout_seconds: 90,
          model_name: "prefill-model",
          max_context_files: 8,
          max_context_bytes: 12000,
        },
        created_at: null,
        updated_at: null,
      },
      runs: [],
    });
    const user = userEvent.setup();
    renderPage("/tasks/new?from=t1");

    await waitFor(() => {
      expect(screen.getByLabelText("来源仓库路径")).toHaveValue("/prefilled/source");
    });
    await user.click(screen.getByText(/高级配置/));
    expect(screen.getByLabelText("模型名称（可选）")).toHaveValue("prefill-model");
    expect(mockedCreateTask).not.toHaveBeenCalled();
  });
});
