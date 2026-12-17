import { AlertTriangle } from "lucide-react";

import type { RunUsage } from "../../api/types";
import { formatNumber } from "../../lib/format";
import { Button } from "../ui";

type Increment = {
  max_model_calls?: number;
  max_tool_calls?: number;
  max_repair_rounds?: number;
  max_tokens?: number;
};

/** Pick the budget line that is closest to exhaustion for the suggested topup. */
function suggestIncrement(usage: RunUsage | null): Increment {
  if (!usage) {
    return { max_tokens: 300_000 };
  }
  const ratios: [Increment, number][] = [
    [{ max_tokens: 300_000 }, usage.maxTokens > 0 ? usage.totalTokens / usage.maxTokens : 0],
    [
      { max_model_calls: 20 },
      usage.maxModelCalls > 0 ? usage.modelCalls / usage.maxModelCalls : 0,
    ],
    [
      { max_tool_calls: 40 },
      usage.maxToolCalls > 0 ? usage.toolCalls / usage.maxToolCalls : 0,
    ],
  ];
  ratios.sort((a, b) => b[1] - a[1]);
  return ratios[0][0];
}

export function BudgetTopupCard({
  usage,
  busy,
  onTopup,
  onStop,
}: {
  usage: RunUsage | null;
  busy: boolean;
  onTopup: (increments: Increment) => void;
  onStop: () => void;
}) {
  const suggestion = suggestIncrement(usage);
  const incrementLabel =
    "max_tokens" in suggestion
      ? `追加 ${formatNumber(suggestion.max_tokens ?? 0)} token`
      : "max_model_calls" in suggestion
        ? `追加 ${suggestion.max_model_calls} 次模型调用`
        : `追加 ${suggestion.max_tool_calls} 次工具调用`;

  return (
    <div className="animate-fade-up rounded-2xl border border-warning/30 bg-warning-soft/45 p-5">
      <div className="flex items-start gap-2.5">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-surface text-warning">
          <AlertTriangle size={16} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-[15px] font-semibold text-ink">预算已用尽 · 任务已暂停</h3>
          <p className="mt-0.5 text-xs leading-relaxed text-ink3">
            已完成的修改与检查点均已保留。可追加预算从中断处继续，无需重新创建任务。
          </p>
          {usage ? (
            <p className="mt-2 text-xs tabular-nums text-ink3">
              模型调用 {usage.modelCalls}/{usage.maxModelCalls || "—"} · 工具调用{" "}
              {usage.toolCalls}
              {usage.maxToolCalls ? `/${usage.maxToolCalls}` : ""} · Token{" "}
              {formatNumber(usage.totalTokens)}
              {usage.maxTokens > 0 ? ` / ${formatNumber(usage.maxTokens)}` : ""}
            </p>
          ) : null}
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">
        <Button
          variant="primary"
          size="sm"
          disabled={busy}
          onClick={() => onTopup(suggestion)}
        >
          {incrementLabel}并继续
        </Button>
        <Button variant="secondary" size="sm" disabled={busy} onClick={onStop}>
          停止并保留产物
        </Button>
      </div>
    </div>
  );
}
