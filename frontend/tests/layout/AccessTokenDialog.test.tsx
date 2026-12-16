import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AccessTokenDialog } from "../../src/components/layout/AccessTokenDialog";
import { clearToken } from "../../src/lib/token";

describe("AccessTokenDialog", () => {
  afterEach(() => {
    clearToken();
  });

  it("saves the token to sessionStorage, closes and reflects configured state", () => {
    const onClose = vi.fn();
    render(<AccessTokenDialog open onClose={onClose} />);
    expect(screen.getByText("未配置")).toBeInTheDocument();

    const input = screen.getByPlaceholderText("粘贴访问令牌…");
    expect(input).toHaveAttribute("type", "password");
    fireEvent.change(input, { target: { value: "  secret-token  " } });

    fireEvent.click(screen.getByRole("button", { name: "显示访问令牌" }));
    expect(input).toHaveAttribute("type", "text");
    fireEvent.click(screen.getByRole("button", { name: "隐藏访问令牌" }));
    expect(input).toHaveAttribute("type", "password");

    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    expect(window.sessionStorage.getItem("migration-agent-token")).toBe("secret-token");
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.getByText("已配置")).toBeInTheDocument();
  });

  it("clears the stored token", () => {
    window.sessionStorage.setItem("migration-agent-token", "secret-token");
    render(<AccessTokenDialog open onClose={() => undefined} />);
    expect(screen.getByText("已配置")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "清除" }));
    expect(window.sessionStorage.getItem("migration-agent-token")).toBeNull();
    expect(screen.getByText("未配置")).toBeInTheDocument();
  });

  it("disables save when the token is blank", () => {
    render(<AccessTokenDialog open onClose={() => undefined} />);
    expect(screen.getByRole("button", { name: "保存" })).toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText("粘贴访问令牌…"), { target: { value: "   " } });
    expect(screen.getByRole("button", { name: "保存" })).toBeDisabled();
  });
});
