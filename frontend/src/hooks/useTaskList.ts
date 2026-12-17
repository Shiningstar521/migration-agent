import { useCallback, useEffect, useRef, useState } from "react";

import { listTasks } from "../api/endpoints";
import type { TaskSummary } from "../api/types";
import { errorMessage } from "../lib/api";

const POLL_INTERVAL_MS = 5_000;

export function useTaskList() {
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const aliveRef = useRef(true);
  const inFlightRef = useRef(false);
  const pendingRefreshRef = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlightRef.current) {
      pendingRefreshRef.current = true;
      return;
    }
    inFlightRef.current = true;
    try {
      do {
        pendingRefreshRef.current = false;
        try {
          const next = await listTasks(50, 0);
          if (aliveRef.current) {
            setTasks(next);
            setError(null);
          }
        } catch (caught) {
          if (aliveRef.current) {
            setError(errorMessage(caught, "加载任务列表失败"));
          }
        }
      } while (pendingRefreshRef.current && aliveRef.current);
    } finally {
      inFlightRef.current = false;
      if (aliveRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    aliveRef.current = true;
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void refresh();
      }
    }, POLL_INTERVAL_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") {
        void refresh();
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      aliveRef.current = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refresh]);

  return { tasks, loading, error, refresh };
}
