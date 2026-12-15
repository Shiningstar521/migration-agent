import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import { listTasks } from "../../src/api/endpoints";
import { TaskListPage } from "../../src/pages/TaskListPage";

vi.mock("../../src/api/endpoints", () => ({
  listTasks: vi.fn(),
}));

const mockedListTasks = vi.mocked(listTasks);

function taskItem() {
  return {
    id: "t1",
    status: "awaiting_confirmation" as const,
    source_path: "/src/repo",
    acceptance_path: "/contract/test.py",
    validation_mode: "host",
    created_at: "2026-12-15T10:00:00Z",
    updated_at: "2026-12-15T10:00:00Z",
    latest_run: {
      id: "r123456789",
      task_id: "t1",
      attempt: 1,
      status: "awaiting_confirmation" as const,
      thread_id: "th",
      workspace_path: "/w",
      start_checkpoint: null,
      result_checkpoint: null,
      stop_reason: null,
      confirmation: null,
      confirmed_at: null,
      plan: null,
      usage: null,
      recovery_attempts: 0,
      recovery_not_before: null,
      source_unchanged: null,
      error_code: null,
      error_message: null,
      created_at: null,
      started_at: null,
      finished_at: null,
    },
  };
}

describe("TaskListPage", () => {
  beforeEach(() => {
    mockedListTasks.mockReset();
  });

  it("renders tasks and refreshes", async () => {
    mockedListTasks.mockResolvedValue({
      items: [taskItem()],
      limit: 20,
      offset: 0,
    });
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <TaskListPage />
      </MemoryRouter>,
    );

    expect(((await screen.findAllByText("/src/repo")).length)).toBeGreaterThan(0);
    expect(screen.getAllByText("等待确认").length).toBeGreaterThanOrEqual(2);

    await user.click(screen.getByRole("button", { name: /刷新/ }));
    expect(mockedListTasks).toHaveBeenCalledTimes(2);
  });

  it("shows an error alert when the request fails", async () => {
    mockedListTasks.mockRejectedValue(new ApiClientError(500, "internal_error", "boom"));
    render(
      <MemoryRouter>
        <TaskListPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText("boom")).toBeInTheDocument();
  });

  it("shows an editorial empty state", async () => {
    mockedListTasks.mockResolvedValue({ items: [], limit: 20, offset: 0 });
    render(
      <MemoryRouter>
        <TaskListPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText("尚无迁移任务")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "新建迁移任务" })).toHaveAttribute(
      "href",
      "/tasks/new",
    );
  });
});
