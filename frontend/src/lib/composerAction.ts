import type { Run, TaskStatus } from "../api/types";

export type ComposerActionKind = "start" | "pause" | "resume" | "new" | "none";

export interface ComposerAction {
  id:
    | "start"
    | "queued"
    | "pausing"
    | "pause"
    | "resume_paused"
    | "resume_interrupted"
    | "awaiting"
    | "new_retry"
    | "new";
  label: string;
  kind: ComposerActionKind;
  disabled: boolean;
  loading: boolean;
}

/**
 * Single source of truth for the composer primary button. The behavior for
 * each id is executed by useTaskWorkspace (start patches description first;
 * resume covers both paused and interrupted runs).
 */
export function composerAction(
  run: Run | null | undefined,
  task: { status: TaskStatus },
): ComposerAction {
  if (!run) {
    if (task.status === "pending") {
      return { id: "start", label: "开始任务", kind: "start", disabled: false, loading: false };
    }
    return { id: "new", label: "新建任务", kind: "new", disabled: false, loading: false };
  }
  switch (run.status) {
    case "queued":
      return { id: "queued", label: "排队中", kind: "none", disabled: true, loading: true };
    case "running":
      if (run.pauseRequested) {
        return { id: "pausing", label: "暂停中…", kind: "none", disabled: true, loading: true };
      }
      return { id: "pause", label: "暂停任务", kind: "pause", disabled: false, loading: false };
    case "paused":
      return { id: "resume_paused", label: "继续任务", kind: "resume", disabled: false, loading: false };
    case "interrupted":
      return {
        id: "resume_interrupted",
        label: "恢复任务",
        kind: "resume",
        disabled: false,
        loading: false,
      };
    case "awaiting_confirmation":
      return { id: "awaiting", label: "待确认计划", kind: "none", disabled: true, loading: false };
    case "failed":
      if (run.errorCode === "budget_exhausted") {
        return { id: "new_retry", label: "新建任务", kind: "new", disabled: false, loading: false };
      }
      return { id: "new", label: "新建任务", kind: "new", disabled: false, loading: false };
    default:
      return { id: "new", label: "新建任务", kind: "new", disabled: false, loading: false };
  }
}
