import { describe, expect, it } from "vitest";

import type { Budget } from "../../src/api/types";
import { BUDGET_PRESETS } from "../../src/lib/budgetPresets";
import { DEFAULT_BUDGET } from "../../src/lib/taskForm";

describe("BUDGET_PRESETS", () => {
  it("standard matches the default budget", () => {
    expect(BUDGET_PRESETS.standard).toEqual(DEFAULT_BUDGET);
  });

  it("high raises every budget that a long migration can exhaust", () => {
    const high = BUDGET_PRESETS.high;
    expect(high.max_model_calls).toBeGreaterThan(DEFAULT_BUDGET.max_model_calls);
    expect(high.max_tool_calls).toBeGreaterThan(DEFAULT_BUDGET.max_tool_calls);
    expect(high.max_repair_rounds).toBeGreaterThan(DEFAULT_BUDGET.max_repair_rounds);
    expect(high.max_tokens).toBeGreaterThan(DEFAULT_BUDGET.max_tokens);
    expect(high.max_execute_turns).toBeGreaterThan(DEFAULT_BUDGET.max_execute_turns);
    expect(high.max_tool_failures).toBeGreaterThan(DEFAULT_BUDGET.max_tool_failures);
  });

  it("presets contain every budget field", () => {
    const fields: (keyof Budget)[] = [
      "max_model_calls",
      "max_tool_calls",
      "max_repair_rounds",
      "max_tokens",
      "max_seconds",
      "max_execute_turns",
      "max_plan_attempts",
      "max_tool_failures",
      "max_context_chars",
    ];
    for (const preset of Object.values(BUDGET_PRESETS)) {
      for (const field of fields) {
        expect(preset[field]).toBeTypeOf("number");
      }
    }
  });
});
