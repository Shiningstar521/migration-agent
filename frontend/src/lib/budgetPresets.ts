import type { Budget } from "../api/types";
import { DEFAULT_BUDGET } from "./taskForm";

export type BudgetPresetName = "standard" | "high" | "unlimited";

export const BUDGET_PRESETS: Record<BudgetPresetName, Budget> = {
  // Small fixtures: evaluation ran 6-9 model calls / ~60k tokens.
  standard: {
    ...DEFAULT_BUDGET,
    max_model_calls: 12,
    max_tool_calls: 40,
    max_repair_rounds: 3,
    max_tokens: 300_000,
    max_seconds: 600,
    max_execute_turns: 12,
    max_tool_failures: 4,
  },
  // Real repository baseline: 24-25 calls, 25 repair rounds, ~1.15M tokens.
  high: { ...DEFAULT_BUDGET },
  // -1 = unlimited for calls/tokens; wall-clock still bounded as a safety net.
  unlimited: {
    ...DEFAULT_BUDGET,
    max_model_calls: -1,
    max_tool_calls: -1,
    max_tokens: -1,
    max_seconds: 1_800,
  },
};

export const BUDGET_PRESET_LABELS: Record<BudgetPresetName, string> = {
  standard: "标准",
  high: "高预算（默认）",
  unlimited: "不限调用和 Token",
};
