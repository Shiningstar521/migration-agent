import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { LifecycleShowcase } from "../../src/components/landing/LifecycleShowcase";

describe("LifecycleShowcase", () => {
  it("renders six step indicators with the first selected", () => {
    render(<LifecycleShowcase />);
    const tabs = screen.getAllByRole("tab");
    expect(tabs).toHaveLength(6);
    expect(screen.getByRole("tab", { name: "只读分析" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: "六步完成一次可审计的迁移" })).toBeInTheDocument();
  });

  it("selects a stage from its indicator and shows the matching panel", () => {
    render(<LifecycleShowcase />);
    const reviewTab = screen.getByRole("tab", { name: "审查导出" });
    fireEvent.click(reviewTab);
    expect(reviewTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "只读分析" })).toHaveAttribute("aria-selected", "false");
    expect(screen.getAllByRole("heading", { name: "审查导出" }).length).toBeGreaterThan(0);
  });

  it("supports arrow-key tab navigation with roving tabindex and tabpanels", () => {
    render(<LifecycleShowcase />);
    const tabs = screen.getAllByRole("tab");
    const first = tabs[0];
    const second = tabs[1];
    expect(first).toHaveAttribute("tabindex", "0");
    expect(second).toHaveAttribute("tabindex", "-1");
    expect(second).toHaveAttribute("aria-controls", "lifecycle-panel-1");
    expect(document.getElementById("lifecycle-panel-1")).toHaveAttribute("role", "tabpanel");

    first.focus();
    fireEvent.keyDown(first, { key: "ArrowRight" });

    expect(second).toHaveAttribute("aria-selected", "true");
    expect(second).toHaveAttribute("tabindex", "0");
    expect(first).toHaveAttribute("tabindex", "-1");
    expect(document.activeElement).toBe(second);
  });
});
