import { Link, NavLink } from "react-router";
import {
  Cpu,
  KeyRound,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  X,
} from "lucide-react";

import type { TaskSummary } from "../../api/types";
import { useResizablePanel } from "../../hooks/useResizablePanel";
import { cn } from "../../lib/cn";
import { LogoMark } from "./Logo";
import { SidebarTaskItem } from "./SidebarTaskItem";
import { ThemeMenu } from "./ThemeMenu";

export interface SidebarProps {
  tasks: TaskSummary[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  collapsed: boolean;
  isNarrow: boolean;
  configured: boolean;
  modelName: string;
  tokenConfigured: boolean;
  onToggleCollapsed: () => void;
  onCloseDrawer: () => void;
  onNewTask: () => void;
  onEditTask: (task: TaskSummary) => void;
  onDeleteTask: (task: TaskSummary) => void;
  onOpenToken: () => void;
  onNavigate: () => void;
}

export function Sidebar({
  tasks,
  loading,
  error,
  onRetry,
  collapsed,
  isNarrow,
  configured,
  modelName,
  tokenConfigured,
  onToggleCollapsed,
  onCloseDrawer,
  onNewTask,
  onEditTask,
  onDeleteTask,
  onOpenToken,
  onNavigate,
}: SidebarProps) {
  const dense = collapsed && !isNarrow;
  const resizable = !isNarrow && !dense;
  const { panelStyle, handleProps, reset } = useResizablePanel({
    storageKey: "ma.sidebar.width",
    defaultWidth: 260,
    minWidth: 200,
    maxWidth: 420,
    handleEdge: "end",
  });

  return (
    <aside
      className={cn(
        "relative flex h-full shrink-0 flex-col border-r border-line bg-sidebar",
        isNarrow ? "w-[min(280px,85vw)]" : dense ? "w-16" : "w-[var(--panel-w)]",
      )}
      style={resizable ? panelStyle : undefined}
      aria-label="侧边栏"
    >
      {resizable ? (
        <div
          role="separator"
          aria-label="调整侧边栏宽度"
          aria-orientation="vertical"
          title="拖拽调整宽度，双击恢复默认"
          tabIndex={0}
          className="resize-handle right-0"
          onDoubleClick={reset}
          onKeyDown={(event) => {
            if (event.key === "Enter") reset();
          }}
          {...handleProps}
        />
      ) : null}
      <div className={cn("flex items-center gap-2.5 px-4 pb-2 pt-4", dense && "flex-col gap-2 px-2")}>
        <Link
          to="/"
          onClick={onNavigate}
          aria-label="返回项目介绍"
          title="返回项目介绍"
          className={cn(
            "flex min-w-0 items-center rounded-lg transition-opacity hover:opacity-80",
            dense ? "justify-center" : "flex-1 gap-2.5",
          )}
        >
          <LogoMark />
          {!dense ? (
            <span className="min-w-0 flex-1 truncate text-[15px] font-semibold tracking-tight">
              Migration Agent
            </span>
          ) : null}
        </Link>
        {isNarrow ? (
          <button
            type="button"
            aria-label="关闭侧边栏"
            onClick={onCloseDrawer}
            className="rounded-lg p-1.5 text-ink3 hover:bg-muted hover:text-ink"
          >
            <X size={16} />
          </button>
        ) : (
          <button
            type="button"
            aria-label={collapsed ? "展开侧边栏" : "折叠侧边栏"}
            title={collapsed ? "展开侧边栏" : "折叠侧边栏"}
            onClick={onToggleCollapsed}
            className="rounded-lg p-1.5 text-ink3 transition-colors hover:bg-muted hover:text-ink"
          >
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
        )}
      </div>

      <div className={cn("pb-2 pt-1", dense ? "px-2" : "px-3")}>
        <button
          type="button"
          onClick={() => {
            onNewTask();
            onNavigate();
          }}
          aria-label="新建任务"
          title={dense ? "新建任务" : undefined}
          className={cn(
            "flex w-full items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2 text-[13px] font-medium text-ink transition-colors hover:border-line2 hover:bg-surface",
            dense && "justify-center px-0",
          )}
        >
          <Plus size={16} className="shrink-0 text-accent" />
          {dense ? null : "新建任务"}
        </button>
      </div>

      <nav className="flex-1 space-y-0.5 overflow-y-auto px-2 py-2" aria-label="任务列表" onClick={onNavigate}>
        {error ? (
          <div className="px-2 py-2 text-[11.5px] leading-5 text-danger">
            <p>{error}</p>
            <button type="button" onClick={onRetry} className="mt-1 font-medium underline">
              重试
            </button>
          </div>
        ) : null}
        {loading && tasks.length === 0 ? (
          <p className="px-2.5 py-2 text-[12px] text-ink3">加载中…</p>
        ) : null}
        {!loading && tasks.length === 0 && !error ? (
          <p className="px-2.5 py-2 text-[12px] text-ink3">暂无任务，点击「新建任务」开始。</p>
        ) : null}
        {tasks.map((task) => (
          <SidebarTaskItem
            key={task.id}
            task={task}
            collapsed={dense}
            onEdit={onEditTask}
            onDelete={onDeleteTask}
          />
        ))}
      </nav>

      <div className="space-y-0.5 border-t border-line p-2">
        <NavLink
          to="/app/settings/model"
          onClick={onNavigate}
          title={dense ? "模型设置" : undefined}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-2.5 rounded-xl px-2.5 py-2 transition-colors",
              dense && "justify-center px-0",
              isActive ? "bg-surface" : "hover:bg-muted/70",
            )
          }
        >
          <Cpu size={16} className="shrink-0 text-ink2" />
          {dense ? (
            <span className={cn("h-1.5 w-1.5 rounded-full", configured ? "bg-success" : "bg-danger")} />
          ) : (
            <span className="min-w-0 flex-1">
              <span className="block text-[13px] font-medium text-ink">模型设置</span>
              <span className="flex items-center gap-1.5 text-[11px] text-ink3">
                <span className={cn("h-1.5 w-1.5 rounded-full", configured ? "bg-success" : "bg-danger")} />
                <span className="truncate">{configured ? modelName : "未配置模型"}</span>
              </span>
            </span>
          )}
        </NavLink>
        <button
          type="button"
          onClick={onOpenToken}
          aria-label="访问令牌"
          title={dense ? "访问令牌" : undefined}
          className={cn(
            "flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-muted/70",
            dense && "justify-center px-0",
          )}
        >
          <KeyRound size={16} className="shrink-0 text-ink2" />
          {dense ? (
            <span className={cn("h-1.5 w-1.5 rounded-full", tokenConfigured ? "bg-success" : "bg-ink3")} />
          ) : (
            <span className="min-w-0 flex-1">
              <span className="block text-[13px] font-medium text-ink">访问令牌</span>
              <span className="flex items-center gap-1.5 text-[11px] text-ink3">
                <span className={cn("h-1.5 w-1.5 rounded-full", tokenConfigured ? "bg-success" : "bg-ink3")} />
                {tokenConfigured ? "已配置" : "未配置"}
              </span>
            </span>
          )}
        </button>
        <ThemeMenu variant="row" collapsed={dense} />
      </div>
    </aside>
  );
}
