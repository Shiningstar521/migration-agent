import { useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { AlertCircle, Settings2 } from "lucide-react";

import { createDraft, deleteDraft, updateDraft } from "../api/endpoints";
import type { Budget } from "../api/types";
import { DeleteDraftModal } from "../components/task/DeleteDraftModal";
import { TaskCreateForm } from "../components/task/TaskCreateForm";
import { Alert, Button, Spinner } from "../components/ui";
import { useModelSettings } from "../hooks/useModelSettings";
import { errorMessage, isUnauthorized } from "../lib/api";
import {
  draftPayloadFromForm,
  validateTaskFormNumbers,
  type TaskFormValues,
} from "../lib/taskForm";
import { requestOpenAccessTokenDialog } from "../lib/token";
import { useTaskCreateInitial } from "../hooks/useTaskCreateInitial";
import { useWorkspaceChrome } from "../components/layout/WorkspaceLayout";

export function TaskCreatePage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { taskId } = useParams();
  const [searchParams] = useSearchParams();
  const { configured, modelName, status: modelStatus, refresh: refreshModelSettings } = useModelSettings();
  const { refreshTasks } = useWorkspaceChrome();
  const editing = Boolean(taskId);
  const fromId = searchParams.get("from");
  const hasRetryReason = searchParams.has("retryReason");
  const retryReason = searchParams.get("retryReason") ?? "";

  const {
    loaded,
    loadError,
    form,
    setForm,
    notice,
    highlightField,
    advancedOpen,
    setAdvancedOpen,
  } = useTaskCreateInitial({
    editing,
    taskId,
    fromId,
    hasRetryReason,
    retryReason,
    locationKey: location.key,
    navigate,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [authError, setAuthError] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const modelLoading = modelStatus === "loading";
  const modelLoadFailed = modelStatus === "error";
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const set = <K extends keyof TaskFormValues>(key: K, value: TaskFormValues[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const setBudget = (key: keyof Budget, raw: string) => {
    const value = Number(raw);
    setForm((prev) => ({
      ...prev,
      budget: { ...prev.budget, [key]: Number.isFinite(value) ? value : 0 },
    }));
  };

  const handleSubmit = async () => {
    if (submitting) {
      return;
    }
    const nextErrors: Record<string, string> = {};
    if (!form.source.trim()) {
      nextErrors.source = "请填写来源仓库路径";
    }
    if (!form.acceptance.trim()) {
      nextErrors.acceptance = "请填写验收契约路径";
    }
    const numericErrors = validateTaskFormNumbers(form);
    Object.assign(nextErrors, numericErrors);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      if (Object.keys(numericErrors).length > 0) {
        setAdvancedOpen(true);
      }
      setFormError("请修正表单中的错误后再提交。");
      return;
    }
    if (!editing && !configured) {
      return;
    }
    setSubmitting(true);
    setFormError(null);
    setAuthError(false);
    try {
      const payload = draftPayloadFromForm(form);
      if (editing && taskId) {
        await updateDraft(taskId, payload);
        await refreshTasks();
        navigate(`/app/tasks/${taskId}`);
      } else {
        const created = await createDraft(payload);
        await refreshTasks();
        navigate(`/app/tasks/${created.id}`);
      }
    } catch (caught) {
      if (isUnauthorized(caught)) {
        setAuthError(true);
      }
      setFormError(errorMessage(caught, editing ? "保存草稿失败" : "创建任务失败"));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async () => {
    if (!taskId || deleting) {
      return;
    }
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteDraft(taskId);
      await refreshTasks();
      setConfirmDelete(false);
      navigate("/app");
    } catch (caught) {
      if ((caught as { status?: number })?.status === 404) {
        await refreshTasks();
        setConfirmDelete(false);
        navigate("/app");
        return;
      }
      if ((caught as { code?: string })?.code === "task_not_deletable") {
        setDeleteError("该任务已开始或已完成，无法删除。");
      } else {
        setDeleteError(errorMessage(caught, "删除草稿失败"));
      }
    } finally {
      setDeleting(false);
    }
  };

  if (!loaded) {
    return (
      <div className="flex h-full items-center justify-center gap-2 text-sm text-ink3">
        <Spinner /> 加载任务配置…
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <Alert tone="danger" className="max-w-md">
          {loadError}
        </Alert>
        <Button variant="primary" onClick={() => navigate("/app")}>
          返回工作区
        </Button>
      </div>
    );
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[760px] px-4 py-6 sm:px-6 sm:py-8">
        <div className="mb-5">
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-ink">
            {editing ? "编辑草稿任务" : "新建迁移任务"}
          </h1>
          <p className="mt-1.5 text-[13px] text-ink2">
            {editing
              ? "修改草稿配置并保存；保存后不会自动执行，仍需在任务页点击「开始任务」。"
              : "填写任务配置并保存为草稿；创建后不会立即执行，需要在任务页点击「开始任务」。"}
          </p>
        </div>

        {modelLoadFailed && !configured ? (
          <div
            role="alert"
            className="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-warning/40 border-l-4 border-l-warning bg-warning-soft px-4 py-3 text-[13px] font-medium leading-5 text-warning"
          >
            <AlertCircle size={17} className="shrink-0" />
            <span className="min-w-0 flex-1">
              模型配置加载失败，暂时无法确认模型是否已配置，请重试或前往模型设置。
            </span>
            <div className="flex shrink-0 flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void refreshModelSettings()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-warning/30 bg-surface px-3 py-1.5 text-[12px] font-medium text-warning transition-colors hover:bg-warning-soft"
              >
                重试
              </button>
              <button
                type="button"
                onClick={() => navigate("/app/settings/model")}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-warning/30 bg-surface px-3 py-1.5 text-[12px] font-medium text-warning transition-colors hover:bg-warning-soft"
              >
                <Settings2 size={13} />
                去设置模型
              </button>
            </div>
          </div>
        ) : !configured && !modelLoading ? (
          <div
            role="alert"
            className="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-danger/40 border-l-4 border-l-danger bg-danger-soft px-4 py-3 text-[13px] font-medium leading-5 text-danger"
          >
            <AlertCircle size={17} className="shrink-0" />
            <span className="min-w-0 flex-1">
              {editing
                ? "尚未配置模型，保存草稿后仍需完成模型设置才能开始任务。"
                : "尚未配置模型，请先完成模型设置后再创建任务。"}
            </span>
            <button
              type="button"
              onClick={() => navigate("/app/settings/model")}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-danger/30 bg-surface px-3 py-1.5 text-[12px] font-medium text-danger transition-colors hover:bg-danger-soft"
            >
              <Settings2 size={13} />
              去设置模型
            </button>
          </div>
        ) : null}

        {notice ? (
          <Alert tone={notice.tone} className="mb-5">
            {notice.message}
          </Alert>
        ) : null}

        {formError ? (
          <Alert
            tone="danger"
            className="mb-5"
            action={
              authError ? (
                <Button variant="secondary" size="sm" onClick={requestOpenAccessTokenDialog}>
                  配置访问令牌
                </Button>
              ) : null
            }
          >
            {formError}
          </Alert>
        ) : null}

        <TaskCreateForm
          form={form}
          editing={editing}
          configured={configured}
          modelLoading={modelLoading}
          modelError={modelLoadFailed}
          modelName={modelName}
          advancedOpen={advancedOpen}
          highlightField={highlightField}
          errors={errors}
          submitting={submitting}
          onAdvancedChange={setAdvancedOpen}
          onChange={set}
          onBudgetChange={setBudget}
          onSubmit={() => void handleSubmit()}
          onCancel={() => navigate(editing && taskId ? `/app/tasks/${taskId}` : "/app")}
          onDelete={() => {
            setDeleteError(null);
            setConfirmDelete(true);
          }}
        />
      </div>

      <DeleteDraftModal
        open={confirmDelete}
        deleting={deleting}
        error={deleteError}
        onClose={() => {
          if (!deleting) {
            setConfirmDelete(false);
            setDeleteError(null);
          }
        }}
        onConfirm={() => void handleDelete()}
      />
    </div>
  );
}
