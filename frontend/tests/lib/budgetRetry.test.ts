import { describe, expect, it } from "vitest";

import type { Budget } from "../../src/api/types";
import {
  adjustBudgetForRetry,
  applyBudgetRetry,
  budgetFieldLabel,
  buildBudgetRetryPath,
  retryBudgetField,
} from "../../src/lib/budgetRetry";

function budget(overrides: Partial<Budget> = {}): Budget {
  return {
    max_model_calls: 12,
    max_tool_calls: 30,
    max_repair_rounds: 2,
    max_tokens: 200_000,
    max_seconds: 600,
    max_execute_turns: 10,
    max_plan_attempts: 2,
    max_tool_failures: 4,
    max_context_chars: 120_000,
    max_repeated_calls: 3,
    ...overrides,
  };
}

describe("adjustBudgetForRetry", () => {
  it("maps the four known stop reasons to their budget fields", () => {
    expect(retryBudgetField("model_call_limit")).toBe("max_model_calls");
    expect(retryBudgetField("tool_call_limit")).toBe("max_tool_calls");
    expect(retryBudgetField("token_limit")).toBe("max_tokens");
    expect(retryBudgetField("time_limit")).toBe("max_seconds");
    expect(retryBudgetField("repair_limit")).toBeNull();
    expect(retryBudgetField("")).toBeNull();
    expect(retryBudgetField(null)).toBeNull();
  });

  it("adjusts model_call_limit with ceil(v * 1.5) and a minimum of v + 1", () => {
    expect(adjustBudgetForRetry(budget({ max_model_calls: 12 }), "model_call_limit").budget.max_model_calls).toBe(18);
    expect(adjustBudgetForRetry(budget({ max_model_calls: 7 }), "model_call_limit").budget.max_model_calls).toBe(11);
    expect(adjustBudgetForRetry(budget({ max_model_calls: 0 }), "model_call_limit").budget.max_model_calls).toBe(1);
    expect(adjustBudgetForRetry(budget({ max_model_calls: 1 }), "model_call_limit").budget.max_model_calls).toBe(2);
  });

  it("adjusts tool_call_limit with ceil(v * 1.5) and a minimum of v + 1", () => {
    expect(adjustBudgetForRetry(budget({ max_tool_calls: 30 }), "tool_call_limit").budget.max_tool_calls).toBe(45);
    expect(adjustBudgetForRetry(budget({ max_tool_calls: 0 }), "tool_call_limit").budget.max_tool_calls).toBe(1);
    expect(adjustBudgetForRetry(budget({ max_tool_calls: 1 }), "tool_call_limit").budget.max_tool_calls).toBe(2);
  });

  it("adjusts token_limit to a multiple of 1000 with a minimum of v + 1000", () => {
    expect(adjustBudgetForRetry(budget({ max_tokens: 200_000 }), "token_limit").budget.max_tokens).toBe(300_000);
    expect(adjustBudgetForRetry(budget({ max_tokens: 0 }), "token_limit").budget.max_tokens).toBe(1000);
    expect(adjustBudgetForRetry(budget({ max_tokens: 1 }), "token_limit").budget.max_tokens).toBe(1001);
    expect(adjustBudgetForRetry(budget({ max_tokens: 1500 }), "token_limit").budget.max_tokens).toBe(3000);
  });

  it("adjusts time_limit with ceil(v * 1.5) and a minimum of v + 1", () => {
    expect(adjustBudgetForRetry(budget({ max_seconds: 600 }), "time_limit").budget.max_seconds).toBe(900);
    expect(adjustBudgetForRetry(budget({ max_seconds: 0 }), "time_limit").budget.max_seconds).toBe(1);
    expect(adjustBudgetForRetry(budget({ max_seconds: 1 }), "time_limit").budget.max_seconds).toBe(2);
  });

  it("caps each field at the backend BudgetRequest limit", () => {
    const model = adjustBudgetForRetry(budget({ max_model_calls: 700 }), "model_call_limit");
    expect(model.budget.max_model_calls).toBe(1000);
    expect(model.change).toMatchObject({ before: 700, after: 1000 });

    const tools = adjustBudgetForRetry(budget({ max_tool_calls: 4999 }), "tool_call_limit");
    expect(tools.budget.max_tool_calls).toBe(5000);

    const tokens = adjustBudgetForRetry(budget({ max_tokens: 19_999_000 }), "token_limit");
    expect(tokens.budget.max_tokens).toBe(20_000_000);

    const time = adjustBudgetForRetry(budget({ max_seconds: 7199 }), "time_limit");
    expect(time.budget.max_seconds).toBe(7200);
  });

  it("does not adjust when the value is already at the cap", () => {
    const atCap = adjustBudgetForRetry(budget({ max_model_calls: 1000 }), "model_call_limit");
    expect(atCap.budget.max_model_calls).toBe(1000);
    expect(atCap.change).toBeNull();
    expect(atCap.reachedCap).toBe(true);
    expect(atCap.reasonLabel).toBe("模型调用上限");
    expect(atCap.cap).toBe(1000);
  });

  it("leaves the budget unchanged for unknown or empty reasons", () => {
    const original = budget();
    for (const reason of ["", null, undefined, "repair_limit", "budget_exhausted"]) {
      const result = adjustBudgetForRetry(original, reason);
      expect(result.budget).toEqual(original);
      expect(result.change).toBeNull();
      expect(result.reachedCap).toBe(false);
    }
  });

  it("never returns a value lower than the original and does not mutate input", () => {
    const original = budget({ max_model_calls: 12 });
    const snapshot = structuredClone(original);
    const result = adjustBudgetForRetry(original, "model_call_limit");
    expect(result.budget.max_model_calls).toBeGreaterThanOrEqual(original.max_model_calls);
    expect(original).toEqual(snapshot);
  });
});

describe("applyBudgetRetry", () => {
  it("returns updated values while preserving unrelated form fields", () => {
    const values = {
      title: "重试任务",
      source: "/repo",
      budget: budget({ max_model_calls: 12 }),
    };
    const result = applyBudgetRetry(values, "model_call_limit");
    expect(result.change).toEqual({
      field: "max_model_calls",
      label: budgetFieldLabel("max_model_calls"),
      before: 12,
      after: 18,
    });
    expect(result.values.title).toBe("重试任务");
    expect(result.values.source).toBe("/repo");
    expect(result.values.budget.max_model_calls).toBe(18);
    expect(values.budget.max_model_calls).toBe(12);
  });

  it("returns unchanged values and no change when the field is capped", () => {
    const values = { budget: budget({ max_tokens: 20_000_000 }) };
    const result = applyBudgetRetry(values, "token_limit");
    expect(result.change).toBeNull();
    expect(result.reachedCap).toBe(true);
    expect(result.cap).toBe(20_000_000);
    expect(result.values.budget.max_tokens).toBe(20_000_000);
  });

  it("returns unchanged values for unknown reasons", () => {
    const values = { budget: budget() };
    const result = applyBudgetRetry(values, "unknown_limit");
    expect(result.change).toBeNull();
    expect(result.reachedCap).toBe(false);
    expect(result.cap).toBeNull();
    expect(result.values).toEqual(values);
  });
});

describe("budgetFieldLabel", () => {
  it("provides Chinese labels for all four retryable fields", () => {
    expect(budgetFieldLabel("max_model_calls")).toBe("模型调用上限");
    expect(budgetFieldLabel("max_tokens")).toBe("Token 预算");
    expect(budgetFieldLabel("max_tool_calls")).toBe("工具调用上限");
    expect(budgetFieldLabel("max_seconds")).toBe("时间上限（秒）");
  });
});

describe("buildBudgetRetryPath", () => {
  it("keeps from and retryReason query parameters and includes an empty retryReason", () => {
    expect(buildBudgetRetryPath("task-1", "token_limit")).toBe(
      "/app/tasks/new?from=task-1&retryReason=token_limit",
    );
    expect(buildBudgetRetryPath("task 1", null)).toBe(
      "/app/tasks/new?from=task%201&retryReason=",
    );
  });
});
