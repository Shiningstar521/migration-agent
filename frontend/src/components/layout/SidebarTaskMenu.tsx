import { MoreHorizontal, Pencil, Trash2 } from "lucide-react";

import type { TaskSummary } from "../../api/types";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "../ui";

export function SidebarTaskMenu({
  task,
  onEdit,
  onDelete,
}: {
  task: TaskSummary;
  onEdit: (task: TaskSummary) => void;
  onDelete: (task: TaskSummary) => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label="任务操作"
          title="任务操作"
          onClick={(event) => event.stopPropagation()}
          className="absolute right-1.5 top-1.5 flex h-6 w-6 items-center justify-center rounded-md text-ink3 opacity-60 transition-colors hover:bg-muted hover:text-ink hover:opacity-100"
        >
          <MoreHorizontal size={14} />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={() => onEdit(task)}>
          <Pencil size={13} className="text-ink3" />
          编辑
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => onDelete(task)} className="text-danger hover:bg-danger-soft">
          <Trash2 size={13} />
          删除
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
