import { ChevronDown, Plus, Trash2 } from "lucide-react";

import type { Budget } from "../../api/types";
import type { RetryableBudgetField } from "../../lib/budgetRetry";
import { cn } from "../../lib/cn";
import type { TaskFormValues } from "../../lib/taskForm";
import {
  Button,
  Disclosure,
  Field,
  inputCls,
  selectCls,
  textareaCls,
} from "../ui";
import { DirectoryPicker } from "./DirectoryPicker";
import { TaskAdvancedFields } from "./TaskAdvancedFields";

export function TaskCreateForm({
  form,
  editing,
  configured,
  modelLoading = false,
  modelError = false,
  modelName,
  advancedOpen,
  highlightField,
  errors,
  submitting,
  onAdvancedChange,
  onChange,
  onBudgetChange,
  onSubmit,
  onCancel,
  onDelete,
}: {
  form: TaskFormValues;
  editing: boolean;
  configured: boolean;
  modelLoading?: boolean;
  modelError?: boolean;
  modelName: string;
  advancedOpen: boolean;
  highlightField: RetryableBudgetField | null;
  errors: Record<string, string>;
  submitting: boolean;
  onAdvancedChange: (open: boolean) => void;
  onChange: <K extends keyof TaskFormValues>(key: K, value: TaskFormValues[K]) => void;
  onBudgetChange: (key: keyof Budget, raw: string) => void;
  onSubmit: () => void;
  onCancel: () => void;
  onDelete: () => void;
}) {
  const modelPlaceholder = configured ? `当前全局模型：${modelName}` : "未配置模型";

  return (
    <div className="space-y-5 rounded-2xl border border-line bg-surface p-4 sm:p-6">
      <Field label="任务标题" hint="可选，留空将根据仓库目录自动生成。">
        <input
          value={form.title}
          onChange={(event) => onChange("title", event.target.value)}
          placeholder="例如：pydantic-demo 迁移"
          className={inputCls}
        />
      </Field>

      <Field label="任务说明" hint="可选，最多 4000 字，作为任务对话首条用户消息展示。">
        <textarea
          rows={3}
          maxLength={4000}
          value={form.description}
          onChange={(event) => onChange("description", event.target.value)}
          placeholder="描述这次迁移的目标或需要注意的地方…"
          className={textareaCls}
        />
      </Field>

      <div className="grid gap-5 sm:grid-cols-2">
        <Field
          label="来源仓库路径"
          required
          error={errors.source}
          htmlFor="task-source-path"
          hint="运行 worker 的本机上的仓库路径，只读不改。"
        >
          <div className="flex items-center gap-2">
            <input
              id="task-source-path"
              value={form.source}
              onChange={(event) => onChange("source", event.target.value)}
              placeholder="/path/to/repository…"
              className={cn(inputCls, "min-w-0")}
            />
            <DirectoryPicker value={form.source} onSelect={(path) => onChange("source", path)} />
          </div>
        </Field>
        <Field
          label="验收契约路径"
          required
          error={errors.acceptance}
          htmlFor="task-acceptance-path"
          hint="独立验收阶段执行的测试契约文件。"
        >
          <div className="flex items-center gap-2">
            <input
              id="task-acceptance-path"
              value={form.acceptance}
              onChange={(event) => onChange("acceptance", event.target.value)}
              placeholder="/path/to/test_contract.py…"
              className={cn(inputCls, "min-w-0")}
            />
            <DirectoryPicker
              value={form.acceptance}
              onSelect={(path) => onChange("acceptance", path)}
              mode="file"
              extensions={[".py"]}
            />
          </div>
        </Field>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="工作区根目录">
          <input
            value={form.workspaceRoot}
            onChange={(event) => onChange("workspaceRoot", event.target.value)}
            placeholder="work/agent-tasks"
            className={inputCls}
          />
        </Field>
        <Field
          label="验证模式"
          htmlFor="task-validation-mode"
          hint={
            form.validationMode === "docker"
              ? "需要本机已安装 Docker，并提前构建验收镜像。"
              : "使用本机 uv 与目标环境执行独立验收。"
          }
        >
          <div className="relative">
            <select
              id="task-validation-mode"
              value={form.validationMode}
              onChange={(event) => onChange("validationMode", event.target.value as "host" | "docker")}
              className={selectCls}
            >
              <option value="host">host（本机执行）</option>
              <option value="docker">docker（容器执行）</option>
            </select>
            <ChevronDown
              size={16}
              className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-ink3"
            />
          </div>
        </Field>
      </div>

      <Field
        label={form.validationMode === "host" ? "目标环境路径" : "目标环境路径（可选）"}
        required={form.validationMode === "host"}
        error={errors.targetProject}
        htmlFor="task-target-project"
        hint={
          form.validationMode === "host"
            ? "host 模式必填：已安装目标版本依赖的 Python 项目目录（含 pyproject.toml / uv.lock）。"
            : "docker 模式可留空，使用验收镜像内的 Python 环境。"
        }
      >
        <div className="flex items-center gap-2">
          <input
            id="task-target-project"
            value={form.targetProject}
            onChange={(event) => onChange("targetProject", event.target.value)}
            placeholder="/path/to/target-environment…"
            className={cn(inputCls, "min-w-0")}
          />
          <DirectoryPicker
            value={form.targetProject}
            onSelect={(path) => onChange("targetProject", path)}
          />
        </div>
      </Field>

      <div className="border-t border-line pt-4">
        <Disclosure label="高级配置" open={advancedOpen} onOpenChange={onAdvancedChange}>
          <TaskAdvancedFields
            form={form}
            modelPlaceholder={modelPlaceholder}
            highlightedField={highlightField}
            errors={errors}
            onChange={onChange}
            onBudgetChange={onBudgetChange}
          />
        </Disclosure>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5">
        <span className="text-xs text-ink3">
          {editing
            ? "编辑草稿不会触发执行；开始任务前请确保模型已配置。"
            : modelLoading
              ? "正在读取模型配置…"
              : modelError
                ? "模型配置加载失败，请重试后再创建任务。"
                : configured
                ? "创建后进入任务页，点击「开始任务」才会真正执行。"
                : "配置模型后才能创建任务。"}
        </span>
        <div className="flex flex-wrap gap-2">
          {editing ? (
            <Button variant="danger" icon={<Trash2 size={15} />} disabled={submitting} onClick={onDelete}>
              删除草稿
            </Button>
          ) : null}
          <Button variant="secondary" disabled={submitting} onClick={onCancel}>
            取消
          </Button>
          <Button
            variant="primary"
            icon={editing ? undefined : <Plus size={16} />}
            loading={submitting}
            disabled={!editing && (modelLoading || modelError || !configured)}
            title={
              !editing && !modelLoading && !modelError && !configured
                ? "请先完成模型设置"
                : undefined
            }
            onClick={onSubmit}
          >
            {editing ? "保存修改" : "创建任务"}
          </Button>
        </div>
      </div>
    </div>
  );
}
