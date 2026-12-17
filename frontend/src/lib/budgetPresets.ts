import type { Budget } from "../api/types";
import { DEFAULT_BUDGET } from "./taskForm";

export type BudgetPresetName = "standard" | "high";

export const BUDGET_PRESETS: Record<BudgetPresetName, Budget> = {
  standard: { ...DEFAULT_BUDGET },
  high: {
    ...DEFAULT_BUDGET,
    max_model_calls: 50,
    max_tool_calls: 120,
    max_repair_rounds: 5,
    max_tokens: 1_000_000,
    max_execute_turns: 16,
    max_tool_failures: 8,
  },
};

export const BUDGET_PRESET_LABELS: Record<BudgetPresetName, string> = {
  standard: "标准",
  high: "高预算",
};
