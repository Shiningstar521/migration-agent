import type { Budget } from "../api/types";

export type RetryableBudgetField =
  | "max_model_calls"
  | "max_tool_calls"
  | "max_tokens"
  | "max_seconds";

export interface BudgetRetryChange {
  field: RetryableBudgetField;
  label: string;
  before: number;
  after: number;
}

export interface BudgetRetryAdjustment {
  budget: Budget;
  change: BudgetRetryChange | null;
  reachedCap: boolean;
  reasonLabel: string | null;
  cap: number | null;
}

export interface BudgetRetryResult<T extends { budget: Budget }>
  extends BudgetRetryAdjustment {
  values: T;
}

interface RetryRule {
  field: RetryableBudgetField;
  cap: number;
  adjust: (value: number) => number;
}

const RETRY_RULES: Record<string, RetryRule> = {
  model_call_limit: {
    field: "max_model_calls",
    cap: 1000,
    adjust: (value) => Math.max(Math.ceil(value * 1.5), value + 1),
  },
  tool_call_limit: {
    field: "max_tool_calls",
    cap: 5000,
    adjust: (value) => Math.max(Math.ceil(value * 1.5), value + 1),
  },
  token_limit: {
    field: "max_tokens",
    cap: 20_000_000,
    adjust: (value) => Math.max(Math.ceil((value * 1.5) / 1000) * 1000, value + 1000),
  },
  time_limit: {
    field: "max_seconds",
    cap: 7200,
    adjust: (value) => Math.max(Math.ceil(value * 1.5), value + 1),
  },
};

const FIELD_LABELS: Record<RetryableBudgetField, string> = {
  max_model_calls: "模型调用上限",
  max_tool_calls: "工具调用上限",
  max_tokens: "Token 预算",
  max_seconds: "时间上限（秒）",
};

export function retryBudgetField(
  reason: string | null | undefined,
): RetryableBudgetField | null {
  if (!reason) {
    return null;
  }
  return RETRY_RULES[reason]?.field ?? null;
}

export function budgetFieldLabel(field: RetryableBudgetField): string {
  return FIELD_LABELS[field];
}

function resolveRule(reason: string | null | undefined): RetryRule | null {
  if (!reason) {
    return null;
  }
  return RETRY_RULES[reason] ?? null;
}

export function adjustBudgetForRetry(
  budget: Budget,
  reason: string | null | undefined,
): BudgetRetryAdjustment {
  const rule = resolveRule(reason);
  if (!rule) {
    return { budget, change: null, reachedCap: false, reasonLabel: null, cap: null };
  }

  const label = budgetFieldLabel(rule.field);
  const before = budget[rule.field];

  if (before >= rule.cap) {
    return {
      budget,
      change: null,
      reachedCap: true,
      reasonLabel: label,
      cap: rule.cap,
    };
  }

  const after = Math.max(before, Math.min(rule.adjust(before), rule.cap));
  if (after === before) {
    return {
      budget,
      change: null,
      reachedCap: true,
      reasonLabel: label,
      cap: rule.cap,
    };
  }

  return {
    budget: { ...budget, [rule.field]: after },
    change: { field: rule.field, label, before, after },
    reachedCap: false,
    reasonLabel: label,
    cap: rule.cap,
  };
}

export function applyBudgetRetry<T extends { budget: Budget }>(
  values: T,
  reason: string | null | undefined,
): BudgetRetryResult<T> {
  const adjustment = adjustBudgetForRetry(values.budget, reason);
  return {
    ...adjustment,
    values: adjustment.change ? { ...values, budget: adjustment.budget } : values,
  };
}

export function buildBudgetRetryPath(taskId: string, stopReason?: string | null): string {
  return `/app/tasks/new?from=${encodeURIComponent(taskId)}&retryReason=${encodeURIComponent(
    stopReason ?? "",
  )}`;
}

