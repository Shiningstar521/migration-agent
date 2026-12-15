import { useCallback, useEffect, useRef } from "react";

import { consumeRunEventStream } from "../api/events";
import type { EventModel, RunDetail } from "../api/types";

export interface UseRunEventStreamOptions {
  runId: string | null;
  cursor: number;
  active: boolean;
  onEvent: (event: EventModel) => void;
  onRun: (run: RunDetail) => void;
  getRunStatus: () => Promise<RunDetail>;
  fetchEvents: (afterId: number) => Promise<EventModel[]>;
}

export function useRunEventStream(options: UseRunEventStreamOptions): {
  restart: () => void;
} {
  const optionsRef = useRef(options);
  const abortRef = useRef<AbortController | null>(null);
  const runIdRef = useRef(options.runId);
  const cursorRef = useRef(options.cursor);

  useEffect(() => {
    optionsRef.current = options;
    runIdRef.current = options.runId;
    cursorRef.current = options.cursor;
  }, [options]);

  const start = useCallback((afterId: number) => {
    abortRef.current?.abort();
    const runId = runIdRef.current;
    if (!runId) {
      abortRef.current = null;
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    void consumeRunEventStream({
      runId,
      initialAfterId: afterId,
      signal: controller.signal,
      onEvent: (event) => optionsRef.current.onEvent(event),
      onStatus: (run) => optionsRef.current.onRun(run),
      getRunStatus: () => optionsRef.current.getRunStatus(),
      fetchEvents: (cursor) => optionsRef.current.fetchEvents(cursor),
    }).catch(() => {
      // The stream reports status through callbacks; surface errors there.
    });
  }, []);

  useEffect(() => {
    if (!options.active || !options.runId) {
      abortRef.current?.abort();
      abortRef.current = null;
      return;
    }
    start(cursorRef.current);
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, [options.active, options.runId, start]);

  const restart = useCallback(() => {
    start(cursorRef.current);
  }, [start]);

  return { restart };
}
