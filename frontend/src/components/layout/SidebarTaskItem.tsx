import { NavLink } from "react-router";

import type { TaskSummary } from "../../api/types";
import { cn } from "../../lib/cn";
import { isEditableDraft } from "../../lib/draft";
import { relativeTime, statusMeta } from "../../lib/format";
import { SidebarTaskMenu } from "./SidebarTaskMenu";

export function SidebarTaskItem({
  task,
  collapsed,
  onEdit,
  onDelete,
}: {
  task: TaskSummary;
  collapsed: boolean;
  onEdit: (task: TaskSummary) => void;
  onDelete: (task: TaskSummary) => void;
}) {
  const meta = statusMeta(task.status);
  const editable = isEditableDraft(task.status, task.latestRunStatus);
  return (
    <div className="group relative" data-testid={`sidebar-task-${task.id}`}>
      <NavLink
        to={`/app/tasks/${task.id}`}
        title={collapsed ? task.title : undefined}
        className={({ isActive }) =>
          cn(
            "block rounded-xl px-2.5 py-2 transition-colors",
            collapsed && "px-2 text-center",
            editable && !collapsed && "pr-8",
            isActive
              ? "border border-line bg-surface"
              : "border border-transparent hover:bg-muted/70",
          )
        }
      >
        {collapsed ? (
          <span className="flex justify-center">
            <span className={cn("h-2 w-2 rounded-full", meta.dot)} />
          </span>
        ) : (
          <>
            <div className="truncate text-[13px] font-medium text-ink">{task.title}</div>
            <div className="mt-1 flex items-center gap-1.5 text-[11px] text-ink3">
              <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", meta.dot)} />
              <span className={cn("truncate", meta.text)}>{meta.label}</span>
              <span className="shrink-0">·</span>
              <span className="shrink-0 tabular-nums">{relativeTime(task.updatedAt)}</span>
            </div>
          </>
        )}
      </NavLink>
      {editable && !collapsed ? (
        <SidebarTaskMenu task={task} onEdit={onEdit} onDelete={onDelete} />
      ) : null}
    </div>
  );
}
