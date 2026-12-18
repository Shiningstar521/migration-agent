import { AlertTriangle } from "lucide-react";

import type { RunUsage } from "../../api/types";
import { formatNumber } from "../../lib/format";
import { Button } from "../ui";

export type BudgetIncrement = {
  max_model_calls?: number;
  max_tool_calls?: number;
  max_repair_rounds?: number;
  max_tokens?: number;
  max_execute_turns?: number;
  max_seconds?: number;
};

type LimitKey = keyof BudgetIncrement;

/** The backend records the exact exhausted budget as budget_topup:<reason>. */
const REASON_TO_FIELD: Record<string, { key: LimitKey; label: string; amount: number }> = {
  model_call_limit: { key: "max_model_calls", label: "模型调用", amount: 20 },
  tool_call_limit: { key: "max_tool_calls", label: "工具调用", amount: 40 },
  token_limit: { key: "max_tokens", label: "Token", amount: 300_000 },
  time_limit: { key: "max_seconds", label: "时间（秒）", amount: 300 },
  max_repair_rounds: { key: "max_repair_rounds", label: "修复轮次", amount: 5 },
  turn_limit: { key: "max_execute_turns", label: "执行轮次", amount: 10 },
};

const MAX_INCREMENT_BY_FIELD: Record<LimitKey, number> = {
  max_model_calls: 1_000,
  max_tool_calls: 5_000,
  max_repair_rounds: 50,
  max_tokens: 20_000_000,
  max_execute_turns: 1_000,
  max_seconds: 7_200,
};

function clampIncrement(entry: { key: LimitKey; label: string; amount: number }) {
  return {
    ...entry,
    amount: Math.min(entry.amount, MAX_INCREMENT_BY_FIELD[entry.key]),
  };
}

function parseExhausted(stopReason: string | null): { key: LimitKey; label: string; amount: number } | null {
  if (!stopReason) return null;
  const reason = stopReason.split(":")[1] ?? "";
  const entry = REASON_TO_FIELD[reason];
  return entry ? clampIncrement(entry) : null;
}

/** Fallback when the reason is missing: pick the closest-to-full visible budget. */
function suggestIncrement(usage: RunUsage | null): { key: LimitKey; label: string; amount: number } {
  if (usage) {
    const ratios: [{ key: LimitKey; label: string; amount: number }, number][] = [
      [{ key: "max_tokens", label: "Token", amount: 300_000 }, usage.maxTokens > 0 ? usage.totalTokens / usage.maxTokens : 0],
      [{ key: "max_model_calls", label: "模型调用", amount: 20 }, usage.maxModelCalls > 0 ? usage.modelCalls / usage.maxModelCalls : 0],
      [{ key: "max_tool_calls", label: "工具调用", amount: 40 }, usage.maxToolCalls > 0 ? usage.toolCalls / usage.maxToolCalls : 0],
    ];
    ratios.sort((a, b) => b[1] - a[1]);
    return clampIncrement(ratios[0][0]);
  }
  return clampIncrement({ key: "max_tokens", label: "Token", amount: 300_000 });
}

export function BudgetTopupCard({
  reason,
  usage,
  busy,
  onTopup,
  onStop,
}: {
  reason: string | null;
  usage: RunUsage | null;
  busy: boolean;
  onTopup: (increments: BudgetIncrement) => void;
  onStop: () => void;
}) {
  const exhausted = parseExhausted(reason) ?? suggestIncrement(usage);
  const amount =
    exhausted.key === "max_tokens" ? formatNumber(exhausted.amount) : String(exhausted.amount);
  const incrementLabel = `追加 ${amount} ${exhausted.label}并继续`;

  return (
    <div className="animate-fade-up rounded-2xl border border-warning/30 bg-warning-soft/45 p-5">
      <div className="flex items-start gap-2.5">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-surface text-warning">
          <AlertTriangle size={16} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-[15px] font-semibold text-ink">预算已用尽 · 任务已暂停</h3>
          <p className="mt-0.5 text-xs leading-relaxed text-ink3">
            <span className="font-medium text-warning">
              {exhausted.key === "max_tokens" ? "已达到 Token 预算" : `${exhausted.label}已达上限`}
            </span>
            ，这是本次暂停的原因。已完成的修改与检查点均已保留，可直接从中断处继续。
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
          onClick={() => onTopup({ [exhausted.key]: exhausted.amount })}
        >
          {incrementLabel}
        </Button>
        <Button variant="secondary" size="sm" disabled={busy} onClick={onStop}>
          停止并保留产物
        </Button>
      </div>
    </div>
  );
}
