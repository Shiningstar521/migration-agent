import type { Run } from "../api/types";

export interface RunActions {
  canConfirm: boolean;
  canCancel: boolean;
  canResume: boolean;
  canPause: boolean;
  isFailed: boolean;
}

const CANCELLABLE = new Set([
  "queued",
  "running",
  "awaiting_confirmation",
  "paused",
  "interrupted",
]);

const RESUMABLE = new Set(["queued", "paused", "interrupted"]);

/** Pure capability table shared by cards, composer and tests. */
export function availableRunActions(run: Run | null | undefined): RunActions {
  if (!run) {
    return { canConfirm: false, canCancel: false, canResume: false, canPause: false, isFailed: false };
  }
  return {
    canConfirm:
      run.status === "awaiting_confirmation" && run.plan !== null && run.confirmation === null,
    canCancel: CANCELLABLE.has(run.status),
    canResume: RESUMABLE.has(run.status),
    canPause: run.status === "running" && !run.pauseRequested,
    isFailed: run.status === "failed",
  };
}
