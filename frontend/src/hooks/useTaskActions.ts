import { useCallback, useRef, useState } from "react";

import {
  cancelRun,
  confirmRun,
  getPreflight,
  pauseRun,
  resumeRun,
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
  const [actionError, setActionError] = useState<ActionError | null>(null);
  const [busy, setBusy] = useState(false);
  const lockRef = useRef(false);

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
  }, []);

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
        setActionError(errorPayload(caught, "批准计划失败"));
        await refreshRunById(targetId).catch(() => undefined);
        return;
      }
      await refreshRunById(targetId).catch(() => undefined);
      onTasksChanged?.();
    });
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run?.id, runId]);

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
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run?.id, runId]);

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
    });
  }, [errorPayload, exclusive, refreshRunById, run]);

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
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run]);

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
  }, [errorPayload, exclusive, onTasksChanged, refreshRunById, run]);

  const startDraft = useCallback(
    async (descriptionInput: string): Promise<boolean> => {
      if (!task || lockRef.current) {
        return false;
      }
      let started = false;
      await exclusive(async () => {
        try {
          const trimmed = descriptionInput.trim();
          if (trimmed && trimmed !== (task.description ?? "").trim()) {
            await updateDraft(task.id, { description: trimmed });
          }
          await startDraftRequest(task.id);
          started = true;
        } catch (caught) {
          const code = errorCodeOf(caught);
          if (code === "task_already_started") {
            setActionError(null);
            await reloadLatest();
            onTasksChanged?.();
          } else if (code === "model_not_configured") {
            setActionError({ code, message: "模型未配置，请先完成模型设置" });
          } else {
            setActionError(errorPayload(caught, "开始任务失败"));
          }
        }
      });
      if (started) {
        await reloadLatest();
        onTasksChanged?.();
      }
      return started;
    },
    [errorPayload, exclusive, onTasksChanged, reloadLatest, task],
  );

  const clearActionError = useCallback(() => setActionError(null), []);

  return {
    actionError,
    busy,
    approve,
    reject,
    pause,
    resume,
    cancel,
    startDraft,
    clearActionError,
  };
}
