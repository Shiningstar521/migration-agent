import type { RunStatus, TaskStatus } from "../api/types";

/**
 * Editable draft: still pending and no non-cancelled run
 * (cancelled runs left by dispatch-failure compensation are allowed).
 */
export function isEditableDraft(
  status: TaskStatus,
  latestRunStatus?: RunStatus | null,
): boolean {
  if (status !== "pending") {
    return false;
  }
  return !latestRunStatus || latestRunStatus === "cancelled";
}
