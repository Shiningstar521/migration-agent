import { AlertTriangle, FileSearch, MessageCircle, RotateCcw } from "lucide-react";

import type { Run } from "../../api/types";
import { retryBudgetField } from "../../lib/budgetRetry";
import { formatNumber } from "../../lib/format";
import { Badge, Button } from "../ui";

interface LimitView {
  label: string;
  current: number;
  limit: number;
}

/** Pick the budget item that actually hit its limit, using the run's stop reason. */
function limitView(run: Run): LimitView {
  const usage = run.usage;
  const field = retryBudgetField(run.stopReason);
  const fallback: LimitView = {
    label: "模型调用",
    current: usage?.modelCalls ?? 0,
    limit: usage?.maxModelCalls ?? 0,
  };
  if (!usage) return fallback;
  switch (field) {
    case "max_tool_calls":
      return { label: "工具调用", current: usage.toolCalls, limit: usage.maxToolCalls };
    case "max_tokens":
      return { label: "Token", current: usage.totalTokens, limit: usage.maxTokens };
    case "max_seconds":
      return {
        label: "时间（秒）",
        current: Math.round(usage.elapsedSeconds ?? 0),
        limit: Math.round(usage.maxSeconds ?? 0),
      };
    default:
      return fallback;
  }
}

export function BudgetFailureCard({
  run,
  onRetry,
  onOpenReview,
  onAsk,
  canReview,
}: {
  run: Run;
  onRetry: () => void;
  onOpenReview: () => void;
  onAsk?: () => void;
  canReview: boolean;
}) {
  const usage = run.usage;
  const limit = limitView(run);
  const percent =
    limit.limit > 0 ? Math.min(100, Math.round((limit.current / limit.limit) * 100)) : 100;

  return (
    <div
      id="failure-card"
      className="animate-fade-up rounded-2xl border border-warning/35 bg-warning-soft/35 p-5"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-surface text-warning">
            <AlertTriangle size={17} />
          </span>
          <div>
            <h3 className="text-[15px] font-semibold text-ink">任务已停止 · 预算耗尽</h3>
            <p className="mt-0.5 text-xs text-ink3">已完成的修改与产物均已保留</p>
          </div>
        </div>
        <Badge tone="warning">预算耗尽</Badge>
      </div>

      {usage ? (
        <div className="mt-4 rounded-xl bg-surface/80 p-3.5">
          <div className="flex items-center justify-between text-[12.5px]">
            <span className="text-ink2">{limit.label}（触顶项）</span>
            <span className="font-medium tabular-nums text-warning">
              {formatNumber(limit.current)} / {formatNumber(limit.limit)} 次
            </span>
          </div>
          <progress className="progress-bar mt-2" value={percent} max={100} aria-label={`${limit.label}进度`} />
          <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-xs tabular-nums text-ink3">
            <span>模型调用 {usage.modelCalls}/{usage.maxModelCalls || "—"}</span>
            <span>工具调用 {usage.toolCalls}{usage.maxToolCalls ? `/${usage.maxToolCalls}` : ""}</span>
            <span>Token {formatNumber(usage.totalTokens)}{usage.maxTokens ? ` / ${formatNumber(usage.maxTokens)}` : ""}</span>
          </div>
        </div>
      ) : null}

      <p className="mt-3.5 text-[13px] leading-6 text-ink2">
        {run.errorMessage ?? "预算达到上限，任务已停止。"}{" "}
        可以基于当前配置提高预算后重新创建任务，或在有改动时先查看已生成的补丁。
      </p>

      <div className="mt-4 flex flex-wrap items-center justify-end gap-2 border-t border-line pt-4">
        {onAsk ? (
          <Button variant="ghost" size="sm" icon={<MessageCircle size={14} />} onClick={onAsk}>
            问问 Agent
          </Button>
        ) : null}
        {canReview ? (
          <Button variant="secondary" size="sm" icon={<FileSearch size={14} />} onClick={onOpenReview}>
            查看已有改动
          </Button>
        ) : null}
        <Button variant="primary" size="sm" icon={<RotateCcw size={14} />} onClick={onRetry}>
          提高预算并重试
        </Button>
      </div>
    </div>
  );
}
