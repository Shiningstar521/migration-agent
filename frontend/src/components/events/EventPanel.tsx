import { PanelRightClose, PanelRightOpen, X } from "lucide-react";

import type { TaskEvent } from "../../api/types";
import { usePersistentState } from "../../hooks/usePersistentState";
import { useResizablePanel } from "../../hooks/useResizablePanel";
import { cn } from "../../lib/cn";
import { statusMeta } from "../../lib/format";
import { Badge } from "../ui";
import { EventStatusBar } from "./EventStatusBar";
import { EventTimeline } from "./EventTimeline";

export function EventPanel({
  status,
  events,
  onOpenReview,
  variant = "panel",
  onClose,
}: {
  status: string;
  events: TaskEvent[];
  onOpenReview: () => void;
  variant?: "panel" | "drawer";
  onClose?: () => void;
}) {
  const [collapsed, setCollapsed] = usePersistentState("ma.events", false);
  const meta = statusMeta(status);
  const isDrawer = variant === "drawer";
  const resizable = !isDrawer && !collapsed;
  const { panelStyle, handleProps, reset } = useResizablePanel({
    storageKey: "ma.events.width",
    defaultWidth: 340,
    minWidth: 260,
    maxWidth: 520,
    handleEdge: "start",
  });

  if (!isDrawer && collapsed) {
    return (
      <aside
        className="flex h-full w-11 shrink-0 flex-col items-center gap-3 border-l border-line bg-surface/55 py-3"
        aria-label="执行事件（已折叠）"
      >
        <button
          type="button"
          aria-label="展开执行事件"
          title="展开执行事件"
          onClick={() => setCollapsed(false)}
          className="rounded-lg p-1.5 text-ink3 transition-colors hover:bg-muted hover:text-ink"
        >
          <PanelRightOpen size={16} />
        </button>
        <span className={cn("h-2 w-2 rounded-full", meta.dot)} title={meta.label} />
        <span className="text-[11px] tabular-nums text-ink3">{events.length}</span>
      </aside>
    );
  }

  return (
    <aside
      className={cn(
        "relative flex h-full shrink-0 flex-col border-l border-line bg-surface/55",
        isDrawer
          ? "w-[min(360px,92vw)] bg-surface shadow-[var(--shadow-popover)]"
          : "w-[var(--panel-w)]",
      )}
      style={resizable ? panelStyle : undefined}
      aria-label="执行事件"
    >
      {resizable ? (
        <div
          role="separator"
          aria-label="调整执行事件栏宽度"
          aria-orientation="vertical"
          title="拖拽调整宽度，双击恢复默认"
          tabIndex={0}
          className="resize-handle left-0"
          onDoubleClick={reset}
          onKeyDown={(event) => {
            if (event.key === "Enter") reset();
          }}
          {...handleProps}
        />
      ) : null}
      <div className="flex h-[52px] shrink-0 items-center justify-between gap-2 border-b border-line px-4">
        <div className="flex items-center gap-2">
          <h2 className="text-[13.5px] font-semibold text-ink">执行事件</h2>
          <Badge tone="neutral">
            <span className="tabular-nums">{events.length}</span> 条
          </Badge>
        </div>
        {isDrawer ? (
          <button
            type="button"
            aria-label="关闭执行事件"
            onClick={onClose}
            className="rounded-lg p-1.5 text-ink3 transition-colors hover:bg-muted hover:text-ink"
          >
            <X size={16} />
          </button>
        ) : (
          <button
            type="button"
            aria-label="折叠执行事件"
            title="折叠执行事件"
            onClick={() => setCollapsed(true)}
            className="rounded-lg p-1.5 text-ink3 transition-colors hover:bg-muted hover:text-ink"
          >
            <PanelRightClose size={16} />
          </button>
        )}
      </div>

      <EventTimeline events={events} />
      <EventStatusBar status={status} onOpenReview={onOpenReview} />
    </aside>
  );
}
