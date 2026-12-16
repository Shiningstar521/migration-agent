import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { SidebarTaskItem } from "../../src/components/layout/SidebarTaskItem";
import type { TaskSummary } from "../../src/api/types";

function summary(overrides: Partial<TaskSummary> = {}): TaskSummary {
  return {
    id: "t1",
    title: "草稿任务",
    status: "pending",
    updatedAt: new Date().toISOString(),
    latestRunStatus: null,
    ...overrides,
  };
}

function renderItem(task: TaskSummary, onEdit = vi.fn(), onDelete = vi.fn()) {
  render(
    <MemoryRouter>
      <SidebarTaskItem task={task} collapsed={false} onEdit={onEdit} onDelete={onDelete} />
    </MemoryRouter>,
  );
  return { onEdit, onDelete };
}

describe("SidebarTaskItem", () => {
  it("shows the action menu only for editable drafts and supports edit/delete", async () => {
    const user = userEvent.setup();
    const { onEdit, onDelete } = renderItem(summary());
    await user.click(screen.getByRole("button", { name: "任务操作" }));
    await user.click(screen.getByRole("menuitem", { name: /编辑/ }));
    expect(onEdit).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "任务操作" }));
    await user.click(screen.getByRole("menuitem", { name: /删除/ }));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  it("treats drafts whose latest run is cancelled as editable", () => {
    renderItem(summary({ latestRunStatus: "cancelled" }));
    expect(screen.getByRole("button", { name: "任务操作" })).toBeInTheDocument();
  });

  it("hides the menu for non-draft or started tasks", () => {
    renderItem(summary({ status: "running", latestRunStatus: "running" }));
    expect(screen.queryByRole("button", { name: "任务操作" })).not.toBeInTheDocument();
  });

  it("hides the menu when a pending task has a non-cancelled run", () => {
    renderItem(summary({ status: "pending", latestRunStatus: "queued" }));
    expect(screen.queryByRole("button", { name: "任务操作" })).not.toBeInTheDocument();
  });
});
