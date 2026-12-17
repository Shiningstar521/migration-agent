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
});
