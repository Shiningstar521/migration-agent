import { render, screen } from "@testing-library/react";
import { vi } from "vitest";

import { PlanCard } from "../../src/components/PlanCard";

it("renders only the fields that are present", () => {
  render(
    <PlanCard
      plan={{ summary: "迁移模型" }}
      canConfirm={false}
      busy={false}
      onApprove={vi.fn()}
      onReject={vi.fn()}
    />,
  );
  expect(screen.getByText("迁移模型")).toBeInTheDocument();
  expect(screen.queryByText("变更文件")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "批准并执行" })).not.toBeInTheDocument();
});

it("renders invalid field types without crashing and disables actions while busy", () => {
  render(
    <PlanCard
      plan={{ summary: 123, files: "nope", steps: ["a", 2], risks: [] }}
      canConfirm
      busy
      onApprove={vi.fn()}
      onReject={vi.fn()}
    />,
  );
  expect(screen.getByRole("button", { name: "批准并执行" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "拒绝计划" })).toBeDisabled();
});

it("renders valid lists and actions when confirmable", () => {
  render(
    <PlanCard
      plan={{
        summary: "迁移应用",
        files: ["a.py", "b.py"],
        steps: ["替换导入"],
        validation: "运行契约",
        risks: ["别名兼容"],
      }}
      canConfirm
      busy={false}
      onApprove={vi.fn()}
      onReject={vi.fn()}
    />,
  );
  expect(screen.getByText("a.py")).toBeInTheDocument();
  expect(screen.getByText("替换导入")).toBeInTheDocument();
  expect(screen.getByText("运行契约")).toBeInTheDocument();
  expect(screen.getByText("别名兼容")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "批准并执行" })).toBeEnabled();
});
