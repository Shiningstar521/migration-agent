import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { Sidebar } from "../../src/components/layout/Sidebar";

function renderSidebar(onNavigate = vi.fn()) {
  render(
    <MemoryRouter>
      <Sidebar
        tasks={[]}
        loading={false}
        error={null}
        onRetry={vi.fn()}
        collapsed={false}
        isNarrow={false}
        configured
        modelName="deepseek-flash"
        tokenConfigured={false}
        onToggleCollapsed={vi.fn()}
        onCloseDrawer={vi.fn()}
        onNewTask={vi.fn()}
        onEditTask={vi.fn()}
        onDeleteTask={vi.fn()}
        onOpenToken={vi.fn()}
        onNavigate={onNavigate}
      />
    </MemoryRouter>,
  );
}

describe("Sidebar", () => {
  it("links the logo and name back to the landing page", async () => {
    const onNavigate = vi.fn();
    renderSidebar(onNavigate);
    const logo = screen.getByRole("link", { name: "返回项目介绍" });
    expect(logo).toHaveAttribute("href", "/");
    await userEvent.setup().click(logo);
    expect(onNavigate).toHaveBeenCalledTimes(1);
  });
});
