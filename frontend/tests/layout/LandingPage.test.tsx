import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getModelSettings } from "../../src/api/endpoints";
import { LandingPage } from "../../src/pages/LandingPage";
import { setToken } from "../../src/lib/token";

vi.mock("../../src/api/endpoints", () => ({
  getModelSettings: vi.fn(),
}));

function renderLanding() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/app" element={<div>工作台首页</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("LandingPage", () => {
  afterEach(() => {
    window.sessionStorage.clear();
    vi.clearAllMocks();
  });

  it("navigates to the workspace from 开始体验 and does not request model settings", () => {
    renderLanding();
    expect(getModelSettings).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /开始体验/ }));
    expect(screen.getByText("工作台首页")).toBeInTheDocument();
    expect(getModelSettings).not.toHaveBeenCalled();
  });

  it("shows token status and opens the access token dialog", () => {
    renderLanding();
    expect(screen.getByRole("button", { name: /访问令牌 · 未配置/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /访问令牌/ }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("reflects a configured token", () => {
    setToken("abc");
    renderLanding();
    expect(screen.getByRole("button", { name: /访问令牌 · 已配置/ })).toBeInTheDocument();
  });
});
