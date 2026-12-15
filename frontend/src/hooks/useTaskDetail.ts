import { useCallback, useEffect, useRef, useState } from "react";

import { cancelRun, confirmRun, getRun, getTask, listEvents, resumeRun } from "../api/endpoints";
import type { ArtifactModel, EventModel, RunDetail, RunListItem, TaskModel } from "../api/types";
import { useRunEventStream } from "./useRunEventStream";
import { availableRunActions } from "../utils/runActions";

export type BusyAction = "approve" | "reject" | "cancel" | "resume";

const ACTIVE_STATUSES = new Set(["queued", "running", "awaiting_confirmation"]);
const POLLING_STATUSES = new Set([...ACTIVE_STATUSES, "interrupted"]);
const TERMINAL_STATUSES = new Set(["succeeded", "failed", "cancelled", "interrupted"]);

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

function sortUnique(events: EventModel[]): EventModel[] {
  const map = new Map<number, EventModel>();
  for (const event of events) {
    map.set(event.id, event);
  }
  return [...map.values()].sort((left, right) => left.id - right.id);
}

function latestId(events: EventModel[]): number {
  return events.reduce((max, event) => Math.max(max, event.id), 0);
}

function pickRun(runs: RunListItem[], runQuery: string | null): RunListItem | null {
  if (runQuery) {
    const selected = runs.find((item) => item.id === runQuery);
    if (selected) {
      return selected;
    }
  }
  return runs.length > 0 ? runs[runs.length - 1] : null;
}

export function useTaskDetail(taskId: string, runQuery: string | null) {
  const [task, setTask] = useState<TaskModel | null>(null);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [artifacts, setArtifacts] = useState<ArtifactModel[]>([]);
  const [events, setEvents] = useState<EventModel[]>([]);
  const [cursor, setCursor] = useState(0);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<BusyAction | null>(null);
  const requestSeq = useRef(0);
  const activeRunIdRef = useRef<string | null>(null);
  const actionLockRef = useRef(false);
  const debounceRef = useRef<number | null>(null);

  const refreshRun = useCallback(async (targetRunId: string) => {
    try {
      const status = await getRun(targetRunId);
      if (activeRunIdRef.current !== targetRunId) {
        return;
      }
      setRun(status.run);
      setArtifacts(status.artifacts);
      if (TERMINAL_STATUSES.has(status.run.status)) {
        try {
          const history = await listEvents(targetRunId, 0, 1000);
          if (activeRunIdRef.current === targetRunId) {
            const ordered = sortUnique(history.events);
            setEvents(ordered);
            setCursor(latestId(ordered));
          }
        } catch {
          // Keep the status update even if final event backfill fails.
        }
      }
    } catch (error) {
      if (activeRunIdRef.current === targetRunId) {
        setActionError(messageOf(error, "刷新运行状态失败"));
      }
    }
  }, []);

  useEffect(() => {
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    let active = true;
    const load = async () => {
      setLoading(true);
      setPageError(null);
      setActionError(null);
      try {
        const response = await getTask(taskId);
        if (!active || seq !== requestSeq.current) {
          return;
        }
        setTask(response.task);
        const selected = pickRun(response.runs, runQuery);
        if (!selected) {
          activeRunIdRef.current = null;
          setRun(null);
          setArtifacts([]);
          setEvents([]);
          setCursor(0);
          return;
        }
        activeRunIdRef.current = selected.id;
        const [status, history] = await Promise.all([
          getRun(selected.id),
          listEvents(selected.id, 0, 1000),
        ]);
        if (!active || seq !== requestSeq.current) {
          return;
        }
        const ordered = sortUnique(history.events);
        setRun(status.run);
        setArtifacts(status.artifacts);
        setEvents(ordered);
        setCursor(latestId(ordered));
      } catch (error) {
        if (active && seq === requestSeq.current) {
          setPageError(messageOf(error, "加载任务详情失败"));
        }
      } finally {
        if (active && seq === requestSeq.current) {
          setLoading(false);
        }
      }
    };
    void Promise.resolve().then(load);
    return () => {
      active = false;
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
        debounceRef.current = null;
      }
    };
  }, [runQuery, taskId]);

  const handleEvent = useCallback(
    (event: EventModel) => {
      setEvents((previous) => sortUnique([...previous, event]));
      setCursor((previous) => Math.max(previous, event.id));
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
      }
      const targetRunId = activeRunIdRef.current;
      debounceRef.current = window.setTimeout(() => {
        debounceRef.current = null;
        if (targetRunId) {
          void refreshRun(targetRunId);
        }
      }, 150);
    },
    [refreshRun],
  );

  const streamActive = Boolean(run && ACTIVE_STATUSES.has(run.status));
  const pollable = Boolean(run && POLLING_STATUSES.has(run.status));
  const pollRunId = run?.id ?? null;

  const { restart: restartStream } = useRunEventStream({
    runId: run?.id ?? null,
    cursor,
    active: streamActive,
    onEvent: handleEvent,
    onRun: (nextRun) => {
      if (nextRun.id !== activeRunIdRef.current) {
        return;
      }
      setRun(nextRun);
      if (TERMINAL_STATUSES.has(nextRun.status)) {
        void refreshRun(nextRun.id);
      }
    },
    getRunStatus: async () => {
      const id = activeRunIdRef.current;
      if (!id) {
        throw new Error("没有选中运行记录");
      }
      return (await getRun(id)).run;
    },
    fetchEvents: async (afterId) => {
      const id = activeRunIdRef.current;
      if (!id) {
        return [];
      }
      return (await listEvents(id, afterId, 1000)).events;
    },
  });

  useEffect(() => {
    if (!pollRunId || !pollable) {
      return;
    }
    const timer = window.setInterval(() => {
      void refreshRun(pollRunId);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [pollRunId, pollable, refreshRun]);

  const runAction = useCallback(
    async (
      action: BusyAction,
      work: () => Promise<{ restartStream?: boolean } | void>,
    ) => {
      if (!run || actionLockRef.current) {
        return;
      }
      actionLockRef.current = true;
      setBusyAction(action);
      setActionError(null);
      try {
        const result = await work();
        await refreshRun(run.id);
        if (result?.restartStream) {
          restartStream();
        }
      } catch (error) {
        setActionError(messageOf(error, "操作失败"));
        await refreshRun(run.id);
      } finally {
        actionLockRef.current = false;
        setBusyAction(null);
      }
    },
    [refreshRun, restartStream, run],
  );

  const approve = useCallback(() => {
    if (!run) return;
    void runAction("approve", async () => {
      const response = await confirmRun(run.id, true);
      return { restartStream: "enqueued" in response };
    });
  }, [run, runAction]);

  const reject = useCallback(() => {
    if (!run) return;
    void runAction("reject", async () => {
      await confirmRun(run.id, false);
    });
  }, [run, runAction]);

  const resume = useCallback(() => {
    if (!run) return;
    void runAction("resume", async () => {
      await resumeRun(run.id);
      return { restartStream: true };
    });
  }, [run, runAction]);

  const cancel = useCallback(() => {
    if (!run) return;
    void runAction("cancel", async () => {
      await cancelRun(run.id);
    });
  }, [run, runAction]);

  return {
    task,
    run,
    artifacts,
    events,
    loading,
    pageError,
    actionError,
    busyAction,
    busy: busyAction !== null,
    actions: availableRunActions(run),
    approve,
    reject,
    resume,
    cancel,
  };
}
