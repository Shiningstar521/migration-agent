import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { RunUsage } from "../../src/api/types";
import { BudgetTopupCard } from "../../src/components/chat/BudgetTopupCard";

const usage = (overrides: Partial<RunUsage> = {}): RunUsage => ({
  modelCalls: 12,
  toolCalls: 19,
  totalTokens: 256_843,
  maxModelCalls: 52,
  maxToolCalls: 120,
  maxTokens: 1_200_000,
  ...overrides,
});

function renderCard(reason: string | null, onTopup = vi.fn(), onStop = vi.fn()) {
  render(
    <BudgetTopupCard
      reason={reason}
      usage={usage()}
      busy={false}
      onTopup={onTopup}
      onStop={onStop}
    />,
  );
  return { onTopup, onStop };
}

describe("BudgetTopupCard", () => {
  it("names the real exhausted budget from stop_reason and tops up that field", async () => {
    const { onTopup } = renderCard("budget_topup:model_call_limit");

    // All three visible budgets are far from full; the real cause is model calls.
    expect(screen.getByText(/模型调用已达上限/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /追加 20 模型调用并继续/ }));
    expect(onTopup).toHaveBeenCalledWith({ max_model_calls: 20 });
  });

  it("handles the execute-turn limit that the old card could not show", async () => {
    const { onTopup } = renderCard("budget_topup:turn_limit");

    expect(screen.getByText(/执行轮次已达上限/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /追加 10 执行轮次并继续/ }));
    expect(onTopup).toHaveBeenCalledWith({ max_execute_turns: 10 });
  });

  it("handles the token limit", async () => {
    const { onTopup } = renderCard("budget_topup:token_limit");
    await userEvent.setup().click(screen.getByRole("button", { name: /追加 300,000 Token并继续/ }));
    expect(onTopup).toHaveBeenCalledWith({ max_tokens: 300_000 });
  });

  it("keeps the completed work when the user stops", async () => {
    const { onStop } = renderCard("budget_topup:model_call_limit");

    expect(screen.getByText(/已完成的修改与检查点均已保留/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /停止并保留产物/ }));
    expect(onStop).toHaveBeenCalledOnce();
  });
});
