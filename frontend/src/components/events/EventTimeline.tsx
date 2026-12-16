import { useEffect, useRef, useState } from "react";
import { ArrowDown } from "lucide-react";

import type { TaskEvent } from "../../api/types";
import { clockTime } from "../../lib/format";
import { eventLabel } from "../../lib/eventLabels";

const BOTTOM_THRESHOLD = 40;

export function EventTimeline({ events }: { events: TaskEvent[] }) {
  const listRef = useRef<HTMLDivElement | null>(null);
  const [follow, setFollow] = useState(true);
  const firstScrollRef = useRef(true);
  const programmaticScrollRef = useRef(false);
  const cleanupProgrammaticRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    const el = listRef.current;
    if (!el || !follow) {
      return;
    }
    if (firstScrollRef.current) {
      firstScrollRef.current = false;
      el.scrollTop = el.scrollHeight;
      return;
    }
    cleanupProgrammaticRef.current?.();
    programmaticScrollRef.current = true;
    let timer: number | null = null;
    const finish = () => {
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
      el.removeEventListener("scrollend", finish);
      programmaticScrollRef.current = false;
      cleanupProgrammaticRef.current = null;
    };
    // scrollend clears the guard exactly when smooth scrolling finishes; the
    // fallback timer covers browsers/environments without scrollend events.
    el.addEventListener("scrollend", finish);
    timer = window.setTimeout(finish, 1_500);
    cleanupProgrammaticRef.current = () => {
      el.removeEventListener("scrollend", finish);
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
    };
    if (typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    } else {
      el.scrollTop = el.scrollHeight;
    }
  }, [events.length, follow]);

  useEffect(
    () => () => {
      cleanupProgrammaticRef.current?.();
      cleanupProgrammaticRef.current = null;
    },
    [],
  );

  const handleScroll = () => {
    const el = listRef.current;
    if (!el || programmaticScrollRef.current) {
      return;
    }
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_THRESHOLD;
    if (atBottom !== follow) {
      setFollow(atBottom);
    }
  };

  const scrollToBottom = () => {
    setFollow(true);
    const el = listRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  };

  return (
    <div className="relative min-h-0 flex-1">
      <div
        ref={listRef}
        onScroll={handleScroll}
        className="h-full space-y-0.5 overflow-y-auto px-2.5 py-3"
        data-testid="event-timeline"
      >
        {events.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs text-ink3">暂无事件，开始任务后会实时刷新。</p>
        ) : (
          events.map((event, index) => (
            <div
              key={event.id}
              className="rounded-lg px-2.5 py-2 transition-colors hover:bg-muted/50"
              data-testid="event-item"
              data-event-id={event.id}
              data-event-type={event.type}
            >
              <div className="flex items-center gap-2 text-[10.5px] text-ink3">
                <span className="font-mono tabular-nums">#{String(index + 1).padStart(2, "0")}</span>
                <span className="tabular-nums">{clockTime(event.at)}</span>
                <span className="ml-auto rounded bg-muted px-1.5 py-0.5 text-[10px] text-ink2">
                  {eventLabel(event.type)}
                </span>
              </div>
              {event.summary ? (
                <p className="mt-1 text-[12.5px] leading-5 text-ink2">{event.summary}</p>
              ) : null}
              <details className="mt-1 text-[11px] text-ink3">
                <summary className="cursor-pointer select-none hover:text-ink2">查看载荷</summary>
                <pre className="mt-1 overflow-x-auto rounded-lg bg-muted p-2 font-mono text-[11px] leading-5 text-ink2">
                  {JSON.stringify(
                    { type: event.type, summary: event.summary, ...(event.payload ?? {}) },
                    null,
                    2,
                  )}
                </pre>
              </details>
            </div>
          ))
        )}
      </div>

      {!follow && events.length > 0 ? (
        <button
          type="button"
          onClick={scrollToBottom}
          className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1.5 text-[12px] font-medium text-ink shadow-[var(--shadow-popover)] transition-colors hover:bg-muted"
        >
          <ArrowDown size={13} />
          回到底部
        </button>
      ) : null}
    </div>
  );
}
