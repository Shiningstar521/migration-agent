import { useCallback, useLayoutEffect, useRef, useState } from "react";

import {
  cancelRun,
  confirmRun,
  getPreflight,
  pauseRun,
  resumeRun,
  topupBudget as topupBudgetRequest,
  startDraft as startDraftRequest,
  updateDraft,
} from "../api/endpoints";
import type { Run, Task } from "../api/types";
import { errorCodeOf, errorMessage } from "../lib/api";
import { preflightErrorMessages } from "../lib/preflightMessages";

export interface ActionError {
  message: string;
  code: string | null;
  details?: string[];
}

export interface TaskActionOptions {
  task: Task | null;
  run: Run | null;
  runId: string | null;
  onTasksChanged?: () => void;
  refreshRunById: (runId: string) => Promise<void>;
  reloadLatest: () => Promise<void>;
}

/** Mutating task actions sharing one busy lock and inline action errors. */
export function useTaskActions({
  task,
  run,
  runId,
  onTasksChanged,
  refreshRunById,
  reloadLatest,
}: TaskActionOptions) {
  const scopeKey = `${task?.id ?? ""}:${run?.id ?? ""}`;
  const [actionErrorState, setActionErrorState] = useState<{
    scope: string;
    error: ActionError;
  } | null>(null);
  const actionError =
    actionErrorState && actionErrorState.scope === scopeKey ? actionErrorState.error : null;
  const setActionError = useCallback(
    (error: ActionError | null) => {
      setActionErrorState(error ? { scope: scopeKey, error } : null);
    },
    [scopeKey],
  );
  const [busy, setBusy] = useState(false);
  const lockRef = useRef(false);
  const currentTaskIdRef = useRef<string | null>(task?.id ?? null);
  const reloadLatestRef = useRef(reloadLatest);
  useLayoutEffect(() => {
    currentTaskIdRef.current = task?.id ?? null;
  }, [task?.id]);
  useLayoutEffect(() => {
    reloadLatestRef.current = reloadLatest;
  }, [reloadLatest]);

  const exclusive = useCallback(async (work: () => Promise<void>) => {
    if (lockRef.current) {
      return;
    }
    lockRef.current = true;
    setBusy(true);
    setActionError(null);
    try {
      await work();
    } finally {
      lockRef.current = false;
      setBusy(false);
    }
  }, [setActionError]);

  const describeError = useCallback((caught: unknown, fallback: string): ActionError => {
    return { message: errorMessage(caught, fallback), code: errorCodeOf(caught) };
  }, []);

  const errorPayload = useCallback(
    (caught: unknown, fallback: string): ActionError => describeError(caught, fallback),
    [describeError],
  );

  const approve = useCallback(() => {
    const targetId = run?.id ?? runId;
    if (!targetId) {
      return;
    }
    void exclusive(async () => {
      try {
        await confirmRun(targetId, true);
      } catch (caught) {
        const code = errorCodeOf(caught);
        if (code === "model_not_configured") {
          setActionError({ code, message: "模型未配置，请先完成模型设置" });
        } else if (code === "preflight_failed") {
          let details: string[] = [];
          try {
            details = preflightErrorMessages(await getPreflight(targetId));
          } catch {
            // Fall back to a generic message below.
          }
          setActionError({
            code,
            message: details.length
              ? `计划批准前检查未通过：${details.join("；")}`
              : "计划批准前检查未通过，请检查任务工作区与检查点",
            details,
          });
        } else {
          setActionError(errorPayload(caught, "批准计划失败"));
        }
        await refreshRunById(targetId).catch(() => undefined);
        return;
      }
      await refreshRunById(targetId).catch(() => undefined);
      onTasksChanged?.();
    });
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run?.id, runId, setActionError]);

  const reject = useCallback(() => {
    const targetId = run?.id ?? runId;
    if (!targetId) {
      return;
    }
    void exclusive(async () => {
      try {
        await confirmRun(targetId, false);
      } catch (caught) {
        setActionError(errorPayload(caught, "拒绝计划失败"));
        await refreshRunById(targetId).catch(() => undefined);
        return;
      }
      await refreshRunById(targetId).catch(() => undefined);
      onTasksChanged?.();
    });
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run?.id, runId, setActionError]);

  const pause = useCallback(() => {
    if (!run) {
      return;
    }
    void exclusive(async () => {
      try {
        await pauseRun(run.id);
      } catch (caught) {
        setActionError(errorPayload(caught, "暂停任务失败"));
        await refreshRunById(run.id).catch(() => undefined);
        return;
      }
      await refreshRunById(run.id).catch(() => undefined);
      onTasksChanged?.();
    });
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run, setActionError]);

  const resume = useCallback(() => {
    if (!run) {
      return;
    }
    void exclusive(async () => {
      try {
        await resumeRun(run.id);
      } catch (caught) {
        const code = errorCodeOf(caught);
        if (code === "model_not_configured") {
          setActionError({ code, message: "模型未配置，请先完成模型设置" });
        } else if (code === "preflight_failed") {
          let details: string[] = [];
          try {
            details = preflightErrorMessages(await getPreflight(run.id));
          } catch {
            // Fall back to a generic message below.
          }
          setActionError({
            code,
            message: details.length
              ? `恢复前检查未通过：${details.join("；")}`
              : "恢复前检查未通过，请检查任务工作区与检查点",
            details,
          });
        } else {
          setActionError(errorPayload(caught, "继续任务失败"));
        }
        await refreshRunById(run.id).catch(() => undefined);
        return;
      }
      await refreshRunById(run.id).catch(() => undefined);
      onTasksChanged?.();
    });
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run, setActionError]);

  const topupBudget = useCallback(
    (increments: { max_model_calls?: number; max_tool_calls?: number; max_repair_rounds?: number;
    max_execute_turns?: number; max_tokens?: number; max_seconds?: number }) => {
      if (!run) {
        return;
      }
      void exclusive(async () => {
        try {
          await topupBudgetRequest(run.id, increments);
        } catch (caught) {
          setActionError(errorPayload(caught, "追加预算失败"));
          await refreshRunById(run.id).catch(() => undefined);
          return;
        }
        await refreshRunById(run.id).catch(() => undefined);
        onTasksChanged?.();
      });
    },
    [errorPayload, exclusive, onTasksChanged, refreshRunById, run, setActionError],
  );

  const cancel = useCallback(() => {
    if (!run) {
      return;
    }
    void exclusive(async () => {
      try {
        await cancelRun(run.id);
      } catch (caught) {
        setActionError(errorPayload(caught, "取消任务失败"));
        await refreshRunById(run.id).catch(() => undefined);
        return;
      }
      await refreshRunById(run.id).catch(() => undefined);
      onTasksChanged?.();
    });
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run, setActionError]);

  const startDraft = useCallback(
    async (descriptionInput: string): Promise<boolean> => {
      if (!task || lockRef.current) {
        return false;
      }
      const startTaskId = task.id;
      const isCurrentTask = () => currentTaskIdRef.current === startTaskId;
      let started = false;
      await exclusive(async () => {
        try {
          const trimmed = descriptionInput.trim();
          const existing = (task.description ?? "").trim();
          const nextDescription =
            !trimmed || trimmed === existing
              ? existing
              : existing
                ? `${existing}\n\n${trimmed}`
                : trimmed;
          if (nextDescription && nextDescription !== existing) {
            await updateDraft(startTaskId, { description: nextDescription });
          }
          await startDraftRequest(startTaskId);
          started = true;
        } catch (caught) {
          const code = errorCodeOf(caught);
          if (code === "task_already_started") {
            if (isCurrentTask()) {
              setActionError(null);
              await reloadLatestRef.current();
            }
            onTasksChanged?.();
          } else if (!isCurrentTask()) {
            return;
          } else if (code === "model_not_configured") {
            setActionError({ code, message: "模型未配置，请先完成模型设置" });
          } else if (code === "validation_environment_unavailable") {
            setActionError({
              code,
              message: `验证环境不可用：${errorMessage(caught, "请检查验证环境配置")}`,
            });
          } else {
            setActionError(errorPayload(caught, "开始任务失败"));
          }
        }
      });
      if (started && isCurrentTask()) {
        await reloadLatestRef.current();
        onTasksChanged?.();
      }
      return started && isCurrentTask();
    },
    [errorPayload, exclusive, onTasksChanged, setActionError, task],
  );

  const clearActionError = useCallback(() => setActionError(null), [setActionError]);

  return {
    actionError,
    busy,
    approve,
    reject,
    pause,
    resume,
    topupBudget,
    cancel,
    startDraft,
    clearActionError,
  };
}
