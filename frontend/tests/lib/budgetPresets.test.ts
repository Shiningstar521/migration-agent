import { describe, expect, it } from "vitest";

import type { Budget } from "../../src/api/types";
import { BUDGET_PRESETS } from "../../src/lib/budgetPresets";
import { DEFAULT_BUDGET } from "../../src/lib/taskForm";

describe("BUDGET_PRESETS", () => {
  it("high matches the default budget", () => {
    expect(BUDGET_PRESETS.high).toEqual(DEFAULT_BUDGET);
  });

  it("standard uses evaluation-sized limits for small fixtures", () => {
    const standard = BUDGET_PRESETS.standard;
    expect(standard.max_model_calls).toBe(12);
    expect(standard.max_repair_rounds).toBe(3);
    expect(standard.max_tokens).toBe(300_000);
  });

  it("unlimited removes call and token caps but keeps a time cap", () => {
    const unlimited = BUDGET_PRESETS.unlimited;
    expect(unlimited.max_model_calls).toBe(-1);
    expect(unlimited.max_tool_calls).toBe(-1);
    expect(unlimited.max_tokens).toBe(-1);
    expect(unlimited.max_seconds).toBeGreaterThan(0);
  });

  it("high fits the evaluated real-repository baseline", () => {
    const high = BUDGET_PRESETS.high;
    expect(high.max_model_calls).toBeGreaterThanOrEqual(40);
    expect(high.max_repair_rounds).toBeGreaterThanOrEqual(25);
    expect(high.max_tokens).toBeGreaterThanOrEqual(1_300_000);
    expect(high.max_tokens).toBeGreaterThan(BUDGET_PRESETS.standard.max_tokens);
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
