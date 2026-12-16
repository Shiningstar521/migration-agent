import { useEffect, useState } from "react";
import type { NavigateFunction } from "react-router";

import { getTask } from "../api/endpoints";
import type { Task } from "../api/types";
import type { RetryableBudgetField } from "../lib/budgetRetry";
import { errorMessage } from "../lib/api";
import { isEditableDraft } from "../lib/draft";
import {
  buildInitialTaskState,
  type RetryNotice,
} from "../lib/taskFormInitial";
import { emptyTaskForm, type TaskFormValues } from "../lib/taskForm";

export interface TaskCreateInitialOptions {
  editing: boolean;
  taskId?: string;
  fromId: string | null;
  hasRetryReason: boolean;
  retryReason: string;
  locationKey: string;
  navigate: NavigateFunction;
}

/** Load edit/retry source data and initialise the create form asynchronously. */
export function useTaskCreateInitial({
  editing,
  taskId,
  fromId,
  hasRetryReason,
  retryReason,
  locationKey,
  navigate,
}: TaskCreateInitialOptions) {
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [form, setForm] = useState<TaskFormValues>(emptyTaskForm);
  const [notice, setNotice] = useState<RetryNotice | null>(null);
  const [highlightField, setHighlightField] = useState<RetryableBudgetField | null>(null);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  useEffect(() => {
    let active = true;
    const applyState = (state: ReturnType<typeof buildInitialTaskState>) => {
      setForm(state.form);
      setNotice(state.notice);
      setHighlightField(state.highlightField);
      setAdvancedOpen(state.advancedOpen);
    };
    const load = async () => {
      setLoaded(false);
      setLoadError(null);
      try {
        if (editing && taskId) {
          const data = await getTask(taskId);
          if (!active) {
            return;
          }
          const latest = [...data.runs].sort((a, b) => a.attempt - b.attempt).at(-1);
          if (!isEditableDraft(data.task.status, latest?.status)) {
            navigate(`/app/tasks/${taskId}`, {
              replace: true,
              state: { editBlockedNotice: "该任务已开始或已完成，无法编辑" },
            });
            return;
          }
          applyState(
            buildInitialTaskState({
              editing: true,
              editTask: data.task,
              hasRetryReason,
              retryReason,
            }),
          );
        } else {
          let sourceTask: Task | null = null;
          if (fromId) {
            try {
              sourceTask = (await getTask(fromId)).task;
            } catch (caught) {
              if ((caught as { status?: number })?.status !== 404) {
                throw caught;
              }
            }
          }
          if (!active) {
            return;
          }
          applyState(
            buildInitialTaskState({
              editing: false,
              sourceTask,
              hasRetryReason,
              retryReason,
            }),
          );
        }
        if (active) {
          setLoaded(true);
        }
      } catch (caught) {
        if (active) {
          setLoadError(errorMessage(caught, "加载任务配置失败"));
          setLoaded(true);
        }
      }
    };
    void load();
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskId, fromId, hasRetryReason, retryReason, editing, locationKey]);

  return {
    loaded,
    loadError,
    form,
    setForm,
    notice,
    highlightField,
    advancedOpen,
    setAdvancedOpen,
  };
}
