import { RotateCcw, XCircle } from "lucide-react";

import type { ReviewSummaryResponse, Run, Task } from "../../api/types";
import { formatNumber } from "../../lib/format";
import { Badge, Button, Spinner } from "../ui";
import { BudgetFailureCard } from "./BudgetFailureCard";
import { BudgetTopupCard } from "./BudgetTopupCard";
import { FailureCard } from "./FailureCard";
import { InterruptedCard } from "./InterruptedCard";
import { PausedCard } from "./PausedCard";
import { PlanCard } from "./PlanCard";
import { TaskResultCard } from "./TaskResultCard";

export interface RunCardHandlers {
  busy: boolean;
  onApprove: () => void;
  onReject: () => void;
  onPause: () => void;
  onResume: () => void;
  onRedeliver: () => void;
  onOpenReview: () => void;
  onExport: () => void;
  onAsk: () => void;
  onRetryBudget: () => void;
  onBudgetTopup: (increments: {
    max_model_calls?: number;
    max_tool_calls?: number;
    max_repair_rounds?: number;
    max_execute_turns?: number;
    max_tokens?: number;
    max_seconds?: number;
  }) => void;
  onStop: () => void;
  onNewTask: () => void;
}

function RunningCard({ run }: { run: Run }) {
  const usage = run.usage;
  const percent =
    usage && usage.maxModelCalls > 0
      ? Math.min(100, Math.round((usage.modelCalls / usage.maxModelCalls) * 100))
      : 0;
  return (
    <div className="animate-fade-up rounded-2xl border border-line bg-surface p-5">
      <div className="flex items-center gap-3">
        <Spinner size={18} />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-ink">
            {run.pauseRequested ? "正在暂停，等待当前调用结束…" : "正在执行迁移…"}
          </p>
          <p className="mt-0.5 text-xs tabular-nums text-ink3">
            {usage
              ? `模型调用 ${usage.modelCalls}/${usage.maxModelCalls || "—"} · 工具调用 ${usage.toolCalls}${usage.maxToolCalls ? `/${usage.maxToolCalls}` : ""} · Token ${formatNumber(usage.totalTokens)}`
              : "已批准计划，开始执行"}
          </p>
        </div>
        <Badge tone="accent">运行中</Badge>
      </div>
      {usage ? (
        <progress className="progress-bar mt-4" value={percent} max={100} aria-label="模型调用进度" />
      ) : null}
      <p className="mt-3 text-xs text-ink3">展开右侧「执行事件」查看当前阶段与每次模型/工具调用。</p>
    </div>
  );
}

export function RunStatusCard({
  run,
  review,
  reviewError,
  onRetryReview,
  handlers,
}: {
  task?: Task;
  run: Run;
  review: ReviewSummaryResponse | null;
  reviewError?: string | null;
  onRetryReview?: () => void;
  handlers: RunCardHandlers;
}) {
  if (run.status === "queued") {
    return (
      <div className="animate-fade-up flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-surface p-5">
        <div className="flex items-center gap-3">
          <Spinner />
          <div>
            <p className="text-sm font-medium text-ink">运行排队中…</p>
            <p className="mt-0.5 text-xs text-ink3">worker 领取后会先做静态分析并生成迁移计划</p>
          </div>
        </div>
        <Button
          variant="secondary"
          size="sm"
          icon={<RotateCcw size={14} />}
          disabled={handlers.busy}
          onClick={handlers.onRedeliver}
        >
          重新投递
        </Button>
      </div>
    );
  }
  if (run.status === "awaiting_confirmation" && run.plan) {
    return (
      <PlanCard
        plan={run.plan}
        busy={handlers.busy}
        onApprove={handlers.onApprove}
        onReject={handlers.onReject}
      />
    );
  }
  if (run.status === "running") {
    return <RunningCard run={run} />;
  }
  if (run.status === "paused" && run.stopReason?.startsWith("budget_topup")) {
    return (
      <BudgetTopupCard
        reason={run.stopReason}
        usage={run.usage}
        busy={handlers.busy}
        onTopup={handlers.onBudgetTopup}
        onStop={handlers.onStop}
      />
    );
  }
  if (run.status === "paused") {
    return (
      <PausedCard
        onResume={handlers.onResume}
        busy={handlers.busy}
        modelUnavailable={run.stopReason === "model_unavailable"}
      />
    );
  }
  if (run.status === "interrupted") {
    return <InterruptedCard />;
  }
  if (run.status === "succeeded") {
    return (
      <TaskResultCard
        run={run}
        review={review}
        reviewError={reviewError}
        onRetryReview={onRetryReview}
        onOpenReview={handlers.onOpenReview}
        onExport={handlers.onExport}
      />
    );
  }
  if (run.status === "failed" && run.errorCode === "budget_exhausted") {
    return (
      <BudgetFailureCard
        run={run}
        canReview={(review?.changed_files.length ?? 0) > 0}
        onRetry={handlers.onRetryBudget}
        onOpenReview={handlers.onOpenReview}
        onAsk={handlers.onAsk}
      />
    );
  }
  if (run.status === "failed") {
    return <FailureCard run={run} onNewTask={handlers.onNewTask} />;
  }
  if (run.status === "cancelled") {
    const rejected = run.stopReason === "plan_rejected";
    return (
      <div className="animate-fade-up rounded-2xl border border-line bg-surface p-5">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-muted text-ink3">
            <XCircle size={17} />
          </span>
          <div>
            <h3 className="text-[15px] font-semibold text-ink">
              {rejected ? "计划已拒绝" : "任务已取消"}
            </h3>
            <p className="mt-0.5 text-xs text-ink3">
              {rejected
                ? "你拒绝了迁移计划，任务未执行，源仓库与任务副本均未改动。"
                : "运行已停止，已完成的工作保留在任务副本中"}
            </p>
          </div>
        </div>
      </div>
    );
  }
  return null;
}
