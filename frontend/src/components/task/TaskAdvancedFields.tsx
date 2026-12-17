import { useState } from "react";

import type { Budget } from "../../api/types";
import {
  BUDGET_PRESETS,
  BUDGET_PRESET_LABELS,
  type BudgetPresetName,
} from "../../lib/budgetPresets";
import type { RetryableBudgetField } from "../../lib/budgetRetry";
import { cn } from "../../lib/cn";
import type { TaskFormValues } from "../../lib/taskForm";
import { Button, Field, inputCls, textareaCls } from "../ui";

export const BUDGET_FIELDS: { key: keyof Budget; label: string }[] = [
  { key: "max_model_calls", label: "模型调用上限" },
  { key: "max_tool_calls", label: "工具调用上限" },
  { key: "max_repair_rounds", label: "修复轮数上限" },
  { key: "max_tokens", label: "Token 上限" },
  { key: "max_seconds", label: "时间上限（秒）" },
  { key: "max_execute_turns", label: "执行轮数上限" },
  { key: "max_plan_attempts", label: "计划尝试上限" },
  { key: "max_tool_failures", label: "工具失败上限" },
  { key: "max_context_chars", label: "上下文字符上限" },
];

export function TaskAdvancedFields({
  form,
  modelPlaceholder,
  highlightedField,
  errors = {},
  onChange,
  onBudgetChange,
}: {
  form: TaskFormValues;
  modelPlaceholder: string;
  highlightedField?: RetryableBudgetField | null;
  errors?: Record<string, string>;
  onChange: <K extends keyof TaskFormValues>(key: K, value: TaskFormValues[K]) => void;
  onBudgetChange: (key: keyof Budget, raw: string) => void;
}) {
  const [activePreset, setActivePreset] = useState<BudgetPresetName | null>(null);

  return (
    <div className="mt-4 space-y-5 rounded-xl bg-muted/50 p-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="镜像名称">
          <input
            value={form.image}
            onChange={(event) => onChange("image", event.target.value)}
            className={inputCls}
          />
        </Field>
        <Field label="超时秒数" error={errors.timeoutSeconds}>
          <input
            type="number"
            value={form.timeoutSeconds}
            onChange={(event) => onChange("timeoutSeconds", event.target.value)}
            className={inputCls}
          />
        </Field>
        <Field label="模型名称（可选）" hint="留空使用全局模型设置中的模型。">
          <input
            value={form.modelName}
            onChange={(event) => onChange("modelName", event.target.value)}
            placeholder={modelPlaceholder}
            className={inputCls}
          />
        </Field>
        <Field label="固定提交（可选）">
          <input
            value={form.sourceCommit}
            onChange={(event) => onChange("sourceCommit", event.target.value)}
            placeholder="Git commit SHA…"
            className={inputCls}
          />
        </Field>
        <Field label="上下文文件上限" error={errors.maxContextFiles}>
          <input
            type="number"
            min={1}
            value={form.maxContextFiles}
            onChange={(event) => onChange("maxContextFiles", event.target.value)}
            className={inputCls}
          />
        </Field>
        <Field label="上下文字节上限" error={errors.maxContextBytes}>
          <input
            type="number"
            min={1}
            value={form.maxContextBytes}
            onChange={(event) => onChange("maxContextBytes", event.target.value)}
            className={inputCls}
          />
        </Field>
      </div>

      <div>
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <p className="text-[13px] font-medium text-ink">预算上限</p>
          <span className="text-xs text-ink3">一键预设：</span>
          {(Object.keys(BUDGET_PRESETS) as (keyof typeof BUDGET_PRESETS)[]).map((name) => (
            <Button
              key={name}
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                const preset = BUDGET_PRESETS[name];
                for (const field of BUDGET_FIELDS) {
                  onBudgetChange(field.key, String(preset[field.key]));
                }
                setActivePreset(name);
              }}
            >
              {BUDGET_PRESET_LABELS[name]}
            </Button>
          ))}
          <span className="text-xs text-ink3">默认高预算，实测可覆盖真实仓库；-1 表示不限</span>
        </div>
        {activePreset === "unlimited" ? (
          <p className="mb-2 rounded-lg bg-warning-soft/50 px-3 py-2 text-xs text-warning">
            无限制档仅受时间上限约束，可能持续消耗 token 且不会自动停止，请谨慎使用。
          </p>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-3">
          {BUDGET_FIELDS.map((field) => {
            const highlighted = highlightedField === field.key;
            const error = errors[`budget.${field.key}`];
            return (
              <label
                key={field.key}
                className="block"
                data-highlighted={highlighted ? "true" : undefined}
              >
                <span className="mb-1 block text-[12px] text-ink2">{field.label}</span>
                <input
                  type="number"
                  value={form.budget[field.key]}
                  onChange={(event) => onBudgetChange(field.key, event.target.value)}
                  className={cn(inputCls, highlighted && "border-accent ring-2 ring-accent/25")}
                />
                {error ? <span className="mt-1 block text-xs text-danger">{error}</span> : null}
              </label>
            );
          })}
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="包含范围（每行一项）">
          <textarea
            rows={3}
            value={form.scopeInclude}
            onChange={(event) => onChange("scopeInclude", event.target.value)}
            placeholder={"sample_app/\ntests/"}
            className={cn(textareaCls, "font-mono text-xs")}
          />
        </Field>
        <Field label="排除范围（每行一项）">
          <textarea
            rows={3}
            value={form.scopeExclude}
            onChange={(event) => onChange("scopeExclude", event.target.value)}
            placeholder={"docs/\nmigrations/"}
            className={cn(textareaCls, "font-mono text-xs")}
          />
        </Field>
      </div>
      <Field label="核心文件（每行一项）">
        <textarea
          rows={2}
          value={form.coreFiles}
          onChange={(event) => onChange("coreFiles", event.target.value)}
          placeholder={"sample_app/models.py"}
          className={cn(textareaCls, "font-mono text-xs")}
        />
      </Field>
    </div>
  );
}
