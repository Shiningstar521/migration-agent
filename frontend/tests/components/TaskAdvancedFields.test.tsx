import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Budget } from "../../src/api/types";
import { BUDGET_PRESETS } from "../../src/lib/budgetPresets";
import type { TaskFormValues } from "../../src/lib/taskForm";
import { DEFAULT_BUDGET } from "../../src/lib/taskForm";
import { TaskAdvancedFields } from "../../src/components/task/TaskAdvancedFields";

const form = {
  budget: { ...DEFAULT_BUDGET },
  image: "migration-agent-runner:py312",
  timeoutSeconds: "300",
  modelName: "",
  sourceCommit: "",
  maxContextFiles: "12",
  maxContextBytes: "40000",
  scopeInclude: "",
  scopeExclude: "",
  coreFiles: "",
} as TaskFormValues;

describe("TaskAdvancedFields budget presets", () => {
  it("applies the high preset to every budget field", async () => {
    const onBudgetChange = vi.fn();
    render(
      <TaskAdvancedFields
        form={form}
        modelPlaceholder="deepseek-flash"
        onChange={vi.fn()}
        onBudgetChange={onBudgetChange}
      />,
    );

    await userEvent.setup().click(screen.getByRole("button", { name: "高预算" }));

    const calls = onBudgetChange.mock.calls as [keyof Budget, string][];
    expect(calls).toHaveLength(9);
    const modelCall = calls.find(([key]) => key === "max_model_calls");
    expect(modelCall?.[1]).toBe(String(BUDGET_PRESETS.high.max_model_calls));
    const toolCall = calls.find(([key]) => key === "max_tool_calls");
    expect(toolCall?.[1]).toBe(String(BUDGET_PRESETS.high.max_tool_calls));
  });

  it("applies the standard preset", async () => {
    const onBudgetChange = vi.fn();
    render(
      <TaskAdvancedFields
        form={form}
        modelPlaceholder="deepseek-flash"
        onChange={vi.fn()}
        onBudgetChange={onBudgetChange}
      />,
    );

    await userEvent.setup().click(screen.getByRole("button", { name: "标准" }));
    expect(onBudgetChange).toHaveBeenCalledWith("max_model_calls", "12");
  });
});
