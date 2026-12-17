import { useTaskActions } from "./useTaskActions";
import { useTaskRunData } from "./useTaskRunData";

export type { ActionError } from "./useTaskActions";

/** Composes workspace data/streaming state with locked task actions. */
export function useTaskWorkspace(
  taskId: string,
  runQuery: string | null,
  onTasksChanged?: () => void,
) {
  const data = useTaskRunData(taskId, runQuery, onTasksChanged);
  const actions = useTaskActions({
    task: data.task,
    run: data.run,
    runId: data.run?.id ?? null,
    onTasksChanged,
    refreshRunById: data.refreshRunById,
    reloadLatest: data.reloadLatest,
  });

  return {
    task: data.task,
    runs: data.runs,
    run: data.run,
    events: data.events,
    review: data.review,
    reviewError: data.reviewError,
    runMissing: data.runMissing,
    refreshRun: data.refreshRun,
    loading: data.loading,
    pageError: data.pageError,
    streamActive: data.streamActive,
    latestEventId: data.latestEventId,
    handleStreamEvent: data.handleStreamEvent,
    reloadLatest: data.reloadLatest,
    ...actions,
  };
}
