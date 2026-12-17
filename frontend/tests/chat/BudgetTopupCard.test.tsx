import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { RunUsage } from "../../src/api/types";
import { BudgetTopupCard } from "../../src/components/chat/BudgetTopupCard";

const usage = (overrides: Partial<RunUsage> = {}): RunUsage => ({
  modelCalls: 40,
  toolCalls: 80,
  totalTokens: 1_300_000,
  maxModelCalls: 40,
  maxToolCalls: 80,
  maxTokens: 1_300_000,
  ...overrides,
});

describe("BudgetTopupCard", () => {
  it("suggests token topup and reports the increments on click", async () => {
    const onTopup = vi.fn();
    render(
      <BudgetTopupCard
        usage={usage()}
        busy={false}
        onTopup={onTopup}
        onStop={vi.fn()}
      />,
    );

    expect(screen.getByText(/预算已用尽/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /追加.*token.*继续/ }));
    expect(onTopup).toHaveBeenCalledWith({ max_tokens: 300_000 });
  });

  it("suggests model-call topup when that budget is closest to exhaustion", async () => {
    const onTopup = vi.fn();
    render(
      <BudgetTopupCard
        usage={usage({ maxTokens: 10_000_000, totalTokens: 1_300_000 })}
        busy={false}
        onTopup={onTopup}
        onStop={vi.fn()}
      />,
    );

    await userEvent.setup().click(screen.getByRole("button", { name: /追加.*模型调用.*继续/ }));
    expect(onTopup).toHaveBeenCalledWith({ max_model_calls: 20 });
  });

  it("keeps the completed work when the user stops", async () => {
    const onStop = vi.fn();
    render(
      <BudgetTopupCard usage={usage()} busy={false} onTopup={vi.fn()} onStop={onStop} />,
    );

    expect(screen.getByText(/已完成的修改与检查点均已保留/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /停止并保留产物/ }));
    expect(onStop).toHaveBeenCalledOnce();
  });
});
