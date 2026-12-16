import type { Task } from "../api/types";
import {
  applyBudgetRetry,
  retryBudgetField,
  type RetryableBudgetField,
} from "./budgetRetry";
import {
  emptyTaskForm,
  taskFormFromTask,
  type TaskFormValues,
} from "./taskForm";

export interface RetryNotice {
  tone: "info" | "warning";
  message: string;
}

export interface InitialTaskFormState {
  form: TaskFormValues;
  notice: RetryNotice | null;
  highlightField: RetryableBudgetField | null;
  advancedOpen: boolean;
}

function baseState(): InitialTaskFormState {
  return {
    form: emptyTaskForm(),
    notice: null,
    highlightField: null,
    advancedOpen: false,
  };
}

/**
 * Build the initial create/edit form state. Source and edit tasks are passed
 * in already-loaded so pages can fetch through the real API.
 */
export function buildInitialTaskState({
  editing,
  editTask,
  sourceTask,
  hasRetryReason,
  retryReason,
}: {
  editing: boolean;
  editTask?: Task | null;
  sourceTask?: Task | null;
  hasRetryReason: boolean;
  retryReason: string;
}): InitialTaskFormState {
  const base = baseState();
  if (editing && editTask) {
    return { ...base, form: taskFormFromTask(editTask) };
  }
  if (!sourceTask) {
    return base;
  }

  let form: TaskFormValues = {
    ...taskFormFromTask(sourceTask),
    title: `${sourceTask.title} · 重试`,
  };
  if (!hasRetryReason) {
    return { ...base, form };
  }

  const retry = applyBudgetRetry(form, retryReason);
  if (retry.change) {
    form = retry.values;
    return {
      form,
      notice: {
        tone: "info",
        message: `已将「${retry.change.label}」从 ${retry.change.before} 提高到 ${retry.change.after}，可继续手动调整后提交。`,
      },
      highlightField: retry.change.field,
      advancedOpen: true,
    };
  }
  if (retry.reachedCap) {
    const field = retryBudgetField(retryReason);
    const before = field ? form.budget[field] : 0;
    return {
      form,
      notice: {
        tone: "warning",
        message: `「${retry.reasonLabel}」当前为 ${before}，已达上限 ${retry.cap}，未自动调整，请手动确认后提交。`,
      },
      highlightField: null,
      advancedOpen: false,
    };
  }
  return {
    form,
    notice: {
      tone: "warning",
      message: retryReason
        ? `未识别预算触顶原因（${retryReason}），未自动调整预算，请手动确认后提交。`
        : "未提供预算触顶原因，未自动调整预算，请手动确认后提交。",
    },
    highlightField: null,
    advancedOpen: false,
  };
}
