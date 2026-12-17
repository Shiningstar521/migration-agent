import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Run } from "../../src/api/types";
import { FailureCard } from "../../src/components/chat/FailureCard";

function failedRun(overrides: Partial<Run> = {}): Run {
  return {
    id: "run-1",
    taskId: "t1",
    attempt: 1,
    status: "failed",
    stopReason: null,
    errorCode: null,
    errorMessage: "任务未能完成。",
    pauseRequested: false,
    confirmation: null,
    plan: null,
    usage: null,
    sourceUnchanged: null,
    createdAt: null,
    startedAt: null,
    finishedAt: null,
    ...overrides,
  };
}

describe("FailureCard", () => {
  it("translates known stop reasons and keeps the raw code as title", () => {
    render(
      <FailureCard
        run={failedRun({ errorCode: "validation_error", stopReason: "validation_timeout" })}
        onNewTask={vi.fn()}
      />,
    );

    const reason = screen.getByText("停止原因 验收超时");
    expect(reason).toHaveAttribute("title", "validation_timeout");
    const code = screen.getByText("错误码 验收异常");
    expect(code).toHaveAttribute("title", "validation_error");
  });

  it("falls back to the raw code for unknown stop reasons", () => {
    render(<FailureCard run={failedRun({ stopReason: "custom_reason" })} onNewTask={vi.fn()} />);

    expect(screen.getByText("停止原因 custom_reason")).toBeInTheDocument();
  });

  it("falls back to the raw error code when it has no translation", () => {
    render(<FailureCard run={failedRun({ errorCode: "custom_error" })} onNewTask={vi.fn()} />);

    expect(screen.getByText("错误码 custom_error")).toBeInTheDocument();
  });
});
