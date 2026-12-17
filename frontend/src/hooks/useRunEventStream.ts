import { useEffect, useRef } from "react";

import { consumeRunEventStream } from "../api/events";
import { getRun, listRawEvents } from "../api/endpoints";
import { mapEvent } from "../api/mappers";
import type { EventModel, TaskEvent } from "../api/types";

export interface RunEventStreamOptions {
  runId: string | null;
  initialCursor: number;
  active: boolean;
  onEvent: (event: TaskEvent) => void;
  onClosed?: () => void;
}

/**
 * Subscribe the selected run's SSE stream while active. Cursor persists for
 * the same run across pause/resume; reconnect/backoff lives in events.ts.
 */
export function useRunEventStream({
  runId,
  initialCursor,
  active,
  onEvent,
  onClosed,
}: RunEventStreamOptions) {
  const cursorRef = useRef(initialCursor);
  const onEventRef = useRef(onEvent);
  const onClosedRef = useRef(onClosed);

  useEffect(() => {
    onEventRef.current = onEvent;
    onClosedRef.current = onClosed;
  });

  useEffect(() => {
    cursorRef.current = initialCursor;
    // Reset the cursor only when switching to another run.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  useEffect(() => {
    if (!runId || !active) {
      return;
    }
    const controller = new AbortController();
    void consumeRunEventStream({
      runId,
      initialAfterId: cursorRef.current,
      signal: controller.signal,
      onEvent: (raw: EventModel) => {
        if (controller.signal.aborted) {
          return;
        }
        cursorRef.current = Math.max(cursorRef.current, raw.id);
        onEventRef.current(mapEvent(raw));
      },
      onStatus: () => {
        if (!controller.signal.aborted) {
          onClosedRef.current?.();
        }
      },
      getRunStatus: async () => {
        const run = await getRun(runId);
        return { status: run.status };
      },
      fetchEvents: (afterId: number) => listRawEvents(runId, afterId, 500),
    });
    return () => controller.abort();
  }, [runId, active]);
}
