import type { RunDetail } from "../api/types";

export interface RunActions {
  canConfirm: boolean;
  canCancel: boolean;
  canResume: boolean;
  isFailed: boolean;
}

const CANCELLABLE = new Set([
  "queued",
  "running",
  "awaiting_confirmation",
  "interrupted",
]);

const RESUMABLE = new Set(["queued", "interrupted"]);

export function availableRunActions(run: RunDetail | null): RunActions {
  if (!run) {
    return { canConfirm: false, canCancel: false, canResume: false, isFailed: false };
  }
  return {
    canConfirm:
      run.status === "awaiting_confirmation" &&
      run.plan !== null &&
      run.confirmation === null,
    canCancel: CANCELLABLE.has(run.status),
    canResume: RESUMABLE.has(run.status),
    isFailed: run.status === "failed",
  };
}
