import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ReviewSummaryResponse, Run } from "../../src/api/types";
import { TaskResultCard } from "../../src/components/chat/TaskResultCard";
import { reviewSummary, taskResponse } from "../helpers/fixtures";

const run: Run = taskResponse({}, [{ status: "succeeded" }]).runs[0];

function renderCard(review: ReviewSummaryResponse | null) {
  return render(
    <TaskResultCard
      run={run}
      review={review}
      onOpenReview={() => undefined}
      onExport={() => undefined}
    />,
  );
}

describe("TaskResultCard", () => {
  it("shows passed text only when validation actually passed", () => {
    renderCard(
      reviewSummary({
        validation: { passed: true, returncode: 0 },
        source_unchanged: true,
      }),
    );
    expect(screen.getAllByText("验收通过").length).toBeGreaterThan(0);
    expect(screen.getByText("已通过独立验收，源仓库保持未修改")).toBeInTheDocument();
    expect(screen.getByText(/源仓库未改变/)).toHaveClass("text-success");
  });

  it("does not claim acceptance passed when passed=false even if returncode=0", () => {
    renderCard(
      reviewSummary({
        validation: { passed: false, returncode: 0 },
        source_unchanged: true,
      }),
    );
    expect(screen.getByText("验收未通过")).toBeInTheDocument();
    expect(screen.getByText("独立验收未通过，请查看验收输出")).toBeInTheDocument();
    expect(screen.queryByText(/已通过独立验收/)).not.toBeInTheDocument();
  });

  it("distinguishes loading review from a loaded review without validation", () => {
    const { unmount } = renderCard(null);
    expect(screen.getByText("正在读取验收结果…")).toBeInTheDocument();
    expect(screen.getByText("等待验收结果")).toBeInTheDocument();
    unmount();

    renderCard(reviewSummary({ validation: null }));
    expect(screen.getByText("未找到验收结果（result 产物缺失或未生成）")).toBeInTheDocument();
    expect(screen.getByText("未找到验收结果")).toBeInTheDocument();
    expect(screen.queryByText("正在读取验收结果…")).not.toBeInTheDocument();
  });

  it("reports source repository changes and unknown status distinctly", () => {
    const { unmount } = renderCard(
      reviewSummary({
        validation: { passed: true, returncode: 0 },
        source_unchanged: false,
      }),
    );
    expect(screen.getByText("已通过独立验收，但源仓库可能已发生变更")).toBeInTheDocument();
    expect(screen.getByText(/源仓库可能已发生变更，请检查/)).toHaveClass("text-danger");
    unmount();

    renderCard(
      reviewSummary({
        validation: { passed: true, returncode: 0 },
        source_unchanged: null,
      }),
    );
    expect(screen.getByText("已通过独立验收，源仓库状态待确认")).toBeInTheDocument();
    expect(screen.getByText("源仓库状态待确认")).toHaveClass("text-warning");
  });
});
