import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Run } from "../../src/api/types";
import { BudgetFailureCard } from "../../src/components/chat/BudgetFailureCard";

const run: Run = {
  id: "run-3d6b1f88",
  taskId: "t1",
  attempt: 1,
  status: "failed",
  stopReason: "model_call_limit",
  errorCode: "budget_exhausted",
  errorMessage: "模型调用次数达到上限（12/12），任务已停止并保留已完成的修改。",
  pauseRequested: false,
  confirmation: null,
  plan: null,
  usage: {
    modelCalls: 12,
    toolCalls: 21,
    totalTokens: 196_400,
    maxModelCalls: 12,
    maxToolCalls: 30,
    maxTokens: 200_000,
  },
  sourceUnchanged: true,
  createdAt: null,
  startedAt: null,
  finishedAt: null,
};

describe("BudgetFailureCard", () => {
  it("offers retry, review (when diff exists) and ask Agent actions", () => {
    const onRetry = vi.fn();
    const onOpenReview = vi.fn();
    const onAsk = vi.fn();
    render(
      <BudgetFailureCard
        run={run}
        canReview
        onRetry={onRetry}
        onOpenReview={onOpenReview}
        onAsk={onAsk}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /提高预算并重试/ }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /查看已有改动/ }));
    expect(onOpenReview).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /问问 Agent/ }));
    expect(onAsk).toHaveBeenCalledTimes(1);
  });

  it("hides the review action when there is no diff artifact", () => {
    render(
      <BudgetFailureCard
        run={run}
        canReview={false}
        onRetry={() => undefined}
        onOpenReview={() => undefined}
      />,
    );
    expect(screen.queryByRole("button", { name: /查看已有改动/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /提高预算并重试/ })).toBeInTheDocument();
  });
});
