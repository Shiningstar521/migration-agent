import type { Run } from "../api/types";

const FINISHED = new Set(["succeeded", "failed", "cancelled"]);

function latestByAttempt(runs: Run[]): Run | null {
  if (runs.length === 0) {
    return null;
  }
  return [...runs].sort((a, b) => a.attempt - b.attempt)[runs.length - 1];
}

/**
 * Review target selection: explicit ?run= wins; otherwise the most recently
 * finished run (succeeded/failed/cancelled by finished_at), else latest run.
 */
export function selectReviewRun(
  runs: Run[],
  runParam: string | null | undefined,
): { run: Run | null; missing: boolean } {
  if (runParam) {
    const exact = runs.find((item) => item.id === runParam);
    if (exact) {
      return { run: exact, missing: false };
    }
  }
  const finished = runs
    .filter((item) => FINISHED.has(item.status))
    .sort((a, b) => {
      const aTime = a.finishedAt ? new Date(a.finishedAt).getTime() : 0;
      const bTime = b.finishedAt ? new Date(b.finishedAt).getTime() : 0;
      return bTime - aTime || b.attempt - a.attempt;
    });
  return { run: finished[0] ?? latestByAttempt(runs), missing: Boolean(runParam) };
}
