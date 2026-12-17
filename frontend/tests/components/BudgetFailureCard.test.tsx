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

  it("highlights the tool budget when tool calls hit the limit", () => {
    const toolRun: Run = {
      ...run,
      stopReason: "tool_call_limit",
      usage: { ...run.usage!, modelCalls: 21, toolCalls: 120, maxToolCalls: 120 },
    };
    render(
      <BudgetFailureCard
        run={toolRun}
        canReview={false}
        onRetry={() => undefined}
        onOpenReview={() => undefined}
      />,
    );
    expect(screen.getByText("工具调用（触顶项）")).toBeInTheDocument();
    expect(screen.getByText("120 / 120 次")).toBeInTheDocument();
    expect(screen.queryByText("模型调用（触顶项）")).not.toBeInTheDocument();
  });

  it("highlights the token budget when tokens hit the limit", () => {
    const tokenRun: Run = {
      ...run,
      stopReason: "token_limit",
      usage: { ...run.usage!, totalTokens: 200_000, maxTokens: 200_000 },
    };
    render(
      <BudgetFailureCard
        run={tokenRun}
        canReview={false}
        onRetry={() => undefined}
        onOpenReview={() => undefined}
      />,
    );
    expect(screen.getByText("Token（触顶项）")).toBeInTheDocument();
  });

  it("highlights the time budget when the time limit was hit", () => {
    const timeRun: Run = {
      ...run,
      stopReason: "time_limit",
      usage: { ...run.usage!, elapsedSeconds: 600, maxSeconds: 600 },
    };
    render(
      <BudgetFailureCard
        run={timeRun}
        canReview={false}
        onRetry={() => undefined}
        onOpenReview={() => undefined}
      />,
    );
    expect(screen.getByText("时间（秒）（触顶项）")).toBeInTheDocument();
    expect(screen.getByText("600 / 600 次")).toBeInTheDocument();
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
