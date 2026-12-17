import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import {
  getReviewSummary,
  getRun,
  getTask,
  listEvents,
} from "../api/endpoints";
import type {
  ReviewSummaryResponse,
  Run,
  Task,
  TaskEvent,
  TaskWorkspaceData,
} from "../api/types";
import { errorMessage } from "../lib/api";

const POLL_INTERVAL_MS = 5_000;
const EVENT_PAGE_SIZE = 1_000;
const MAX_EVENT_PAGES = 10;
const TERMINAL = new Set(["succeeded", "failed", "cancelled", "interrupted"]);
const STREAM_ACTIVE = new Set(["queued", "running", "awaiting_confirmation", "paused"]);
const POLLABLE = new Set(["queued", "running", "awaiting_confirmation", "paused", "interrupted"]);

/** Load the run's events in ascending order, following `after_id` pages. */
async function listAllEvents(runId: string): Promise<TaskEvent[]> {
  const events: TaskEvent[] = [];
  let afterId = 0;
  for (let page = 0; page < MAX_EVENT_PAGES; page += 1) {
    const batch = await listEvents(runId, afterId, EVENT_PAGE_SIZE);
    events.push(...batch);
    if (batch.length < EVENT_PAGE_SIZE) {
      break;
    }
    afterId = batch[batch.length - 1].id;
  }
  return events;
}

function mergeEvents(previous: TaskEvent[], incoming: TaskEvent[]): TaskEvent[] {
  const map = new Map<number, TaskEvent>();
  for (const event of previous) {
    map.set(event.id, event);
  }
  for (const event of incoming) {
    map.set(event.id, event);
  }
  return [...map.values()].sort((a, b) => a.id - b.id);
}

/** Loads task/run/events/review data and keeps the selected run fresh. */
export function useTaskRunData(
  taskId: string,
  runQuery: string | null,
  onTasksChanged?: () => void,
) {
  const [task, setTask] = useState<Task | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [review, setReview] = useState<ReviewSummaryResponse | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [runMissing, setRunMissing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);

  const selectedRunIdRef = useRef<string | null>(null);
  const loadedTaskIdRef = useRef<string | null>(null);
  const currentTaskIdRef = useRef(taskId);
  useLayoutEffect(() => {
    currentTaskIdRef.current = taskId;
  }, [taskId]);
  const requestSeqRef = useRef(0);
  const detailSeqRef = useRef(0);
  const debounceRef = useRef<number | null>(null);
  const statusRef = useRef<string | null>(null);
  const onTasksChangedRef = useRef(onTasksChanged);
  const aliveRef = useRef(true);

  useEffect(() => {
    onTasksChangedRef.current = onTasksChanged;
  });

  useEffect(() => {
    aliveRef.current = true;
    return () => {
      aliveRef.current = false;
    };
  }, []);

  const refreshRunById = useCallback(async (runId: string) => {
    const seq = detailSeqRef.current + 1;
    detailSeqRef.current = seq;
    const detail = await getRun(runId);
    if (
      !aliveRef.current ||
      selectedRunIdRef.current !== runId ||
      seq !== detailSeqRef.current
    ) {
      return;
    }
    const previousStatus = statusRef.current;
    statusRef.current = detail.status;
    setRun(detail);
    if (previousStatus !== null && previousStatus !== detail.status) {
      onTasksChangedRef.current?.();
    }
    if (!TERMINAL.has(detail.status)) {
      return;
    }
    const [reviewResult, historyResult] = await Promise.allSettled([
      getReviewSummary(runId),
      listAllEvents(runId),
    ]);
    if (
      !aliveRef.current ||
      selectedRunIdRef.current !== runId ||
      seq !== detailSeqRef.current
    ) {
      return;
    }
    // Review is best-effort: a failing review endpoint must not hide run state.
    if (reviewResult.status === "fulfilled") {
      setReview(reviewResult.value);
      setReviewError(null);
    } else {
      setReviewError(errorMessage(reviewResult.reason, "加载验收结果失败"));
    }
    if (historyResult.status === "fulfilled") {
      setEvents((prev) => mergeEvents(prev, historyResult.value));
    }
  }, []);

  const loadAll = useCallback(
    async (showSpinner: boolean, overrideRunQuery?: string | null) => {
      const requestTaskId = taskId;
      if (requestTaskId !== currentTaskIdRef.current) {
        return null;
      }
      const seq = requestSeqRef.current + 1;
      requestSeqRef.current = seq;
      detailSeqRef.current += 1;
      const query = overrideRunQuery === undefined ? runQuery : overrideRunQuery;
      const switchingTask = loadedTaskIdRef.current !== requestTaskId;
      const isCurrentRequest = () =>
        aliveRef.current &&
        requestTaskId === currentTaskIdRef.current &&
        loadedTaskIdRef.current === requestTaskId &&
        seq === requestSeqRef.current;
      if (switchingTask) {
        loadedTaskIdRef.current = requestTaskId;
        selectedRunIdRef.current = null;
        statusRef.current = null;
        setTask(null);
        setRuns([]);
        setRun(null);
        setEvents([]);
        setReview(null);
        setReviewError(null);
        setRunMissing(false);
        setPageError(null);
      }
      if (showSpinner || switchingTask) {
        setLoading(true);
        setPageError(null);
      }
      try {
        const data: TaskWorkspaceData = await getTask(requestTaskId);
        if (!isCurrentRequest()) {
          return data;
        }
        setTask(data.task);
        setPageError(null);
        const sorted = [...data.runs].sort((a, b) => a.attempt - b.attempt);
        setRuns(sorted);
        const exact = query ? sorted.find((item) => item.id === query) : undefined;
        const fallback = sorted[sorted.length - 1] ?? null;
        const selected = exact ?? fallback;
        setRunMissing(Boolean(query && !exact && fallback));
        if (!selected) {
          selectedRunIdRef.current = null;
          statusRef.current = null;
          setRun(null);
          setEvents([]);
          setReview(null);
          setReviewError(null);
          return data;
        }
        if (selectedRunIdRef.current !== selected.id) {
          setRun(null);
          setEvents([]);
          setReview(null);
          setReviewError(null);
        }
        selectedRunIdRef.current = selected.id;
        const [detailResult, eventsResult, reviewResult] = await Promise.allSettled([
          getRun(selected.id),
          listAllEvents(selected.id),
          getReviewSummary(selected.id),
        ]);
        if (!isCurrentRequest()) {
          return data;
        }
        if (detailResult.status === "rejected") {
          setPageError(errorMessage(detailResult.reason, "加载运行状态失败"));
          setRun(null);
          return data;
        }
        const detail = detailResult.value;
        setPageError(null);
        statusRef.current = detail.status;
        setRun(detail);
        if (eventsResult.status === "fulfilled") {
          setEvents((prev) => mergeEvents(prev, eventsResult.value));
        }
        if (reviewResult.status === "fulfilled") {
          setReview(reviewResult.value);
          setReviewError(null);
        } else {
          setReviewError(errorMessage(reviewResult.reason, "加载验收结果失败"));
        }
        return data;
      } catch (caught) {
        if (isCurrentRequest()) {
          setPageError(errorMessage(caught, "加载任务详情失败"));
        }
        return null;
      } finally {
        if (isCurrentRequest()) {
          setLoading(false);
        }
      }
    },
    [runQuery, taskId],
  );

  useEffect(() => {
    void loadAll(true, runQuery);
    return () => {
      requestSeqRef.current += 1;
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
        debounceRef.current = null;
      }
    };
  }, [loadAll, runQuery]);

  const handleStreamEvent = useCallback(
    (event: TaskEvent) => {
      setEvents((prev) => mergeEvents(prev, [event]));
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
      }
      debounceRef.current = window.setTimeout(() => {
        debounceRef.current = null;
        const id = selectedRunIdRef.current;
        if (id) {
          void refreshRunById(id).catch(() => undefined);
        }
      }, 150);
    },
    [refreshRunById],
  );

  const streamActive = Boolean(run && STREAM_ACTIVE.has(run.status));
  const latestEventId = events.reduce((max, event) => Math.max(max, event.id), 0);
  const activeRunId = run?.id ?? null;
  const activeRunStatus = run?.status ?? null;

  useEffect(() => {
    if (!activeRunId || !activeRunStatus || !POLLABLE.has(activeRunStatus)) {
      return;
    }
    const runId = activeRunId;
    const tick = () => {
      void refreshRunById(runId).catch(() => undefined);
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") {
        tick();
      }
    };
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        tick();
      }
    }, POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
    };
  }, [activeRunId, activeRunStatus, refreshRunById]);

  const reloadLatest = useCallback(async () => {
    await loadAll(false, null);
  }, [loadAll]);

  const refreshRun = useCallback(() => {
    const id = selectedRunIdRef.current;
    if (id) {
      void refreshRunById(id).catch(() => undefined);
    }
  }, [refreshRunById]);

  return {
    task,
    runs,
    run,
    events,
    review,
    reviewError,
    runMissing,
    loading: loading || (task !== null && task.id !== taskId),
    pageError,
    streamActive,
    latestEventId,
    handleStreamEvent,
    refreshRunById,
    reloadLatest,
    refreshRun,
  };
}
