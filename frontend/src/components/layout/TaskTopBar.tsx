import { ListTree, Menu } from "lucide-react";

import { cn } from "../../lib/cn";
import { relativeTime, statusMeta } from "../../lib/format";
import { Badge } from "../ui";

export function TaskTopBar({
  title,
  status,
  isNarrow,
  source,
  updatedAt,
  eventCount,
  onOpenSidebar,
  onOpenEvents,
}: {
  title: string;
  status: string;
  isNarrow: boolean;
  source?: string;
  updatedAt?: string;
  eventCount: number;
  onOpenSidebar: () => void;
  onOpenEvents: () => void;
}) {
  const meta = statusMeta(status);

  if (isNarrow) {
    return (
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-line bg-bg px-3">
        <button
          type="button"
          aria-label="打开任务列表"
          onClick={onOpenSidebar}
          className="rounded-lg p-1.5 text-ink2 transition-colors hover:bg-muted"
        >
          <Menu size={18} />
        </button>
        <span
          className={cn("h-2 w-2 shrink-0 rounded-full", meta.dot)}
          title={meta.label}
          aria-label={meta.label}
        />
        <h1 className="min-w-0 flex-1 truncate text-[14px] font-medium text-ink">{title}</h1>
        <button
          type="button"
          onClick={onOpenEvents}
          className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-[12px] font-medium text-ink2 transition-colors hover:border-line2 hover:text-ink"
        >
          <ListTree size={14} />
          执行事件
          <span className="rounded-full bg-muted px-1.5 text-[11px] tabular-nums text-ink3">
            {eventCount}
          </span>
        </button>
      </header>
    );
  }

  return (
    <header className="flex h-[52px] shrink-0 items-center justify-between gap-3 border-b border-line bg-bg/95 px-6">
      <div className="flex min-w-0 items-center gap-2.5">
        <h1 className="truncate text-[14px] font-medium text-ink">{title}</h1>
        <Badge tone={meta.badge}>{meta.label}</Badge>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {source ? (
          <div className="hidden min-w-0 items-center gap-2 text-[11.5px] text-ink3 xl:flex">
            <span className="max-w-[280px] truncate font-mono">{source}</span>
            <span>·</span>
            <span className="shrink-0">{relativeTime(updatedAt)}</span>
          </div>
        ) : null}
      </div>
    </header>
  );
}
