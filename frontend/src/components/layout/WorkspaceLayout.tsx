import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { Outlet, useLocation, useNavigate } from "react-router";

import { ApiClientError } from "../../api/client";
import { deleteDraft } from "../../api/endpoints";
import type { TaskSummary } from "../../api/types";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { usePersistentState } from "../../hooks/usePersistentState";
import { useTaskList } from "../../hooks/useTaskList";
import { useModelSettings } from "../../hooks/useModelSettings";
import { OPEN_TOKEN_DIALOG_EVENT, useAccessToken } from "../../lib/token";
import { Button, Modal, TooltipProvider } from "../ui";
import { AccessTokenDialog } from "./AccessTokenDialog";
import { MobileDrawer } from "./MobileDrawer";
import { Sidebar } from "./Sidebar";
import { WorkspaceTopBar } from "./WorkspaceTopBar";

interface WorkspaceChromeValue {
  isNarrow: boolean;
  openSidebar: () => void;
  refreshTasks: () => Promise<void>;
}

const WorkspaceChromeContext = createContext<WorkspaceChromeValue>({
  isNarrow: false,
  openSidebar: () => undefined,
  refreshTasks: async () => undefined,
});

export function useWorkspaceChrome(): WorkspaceChromeValue {
  return useContext(WorkspaceChromeContext);
}

function narrowTitle(pathname: string): string {
  if (pathname === "/app") {
    return "开始新任务";
  }
  if (pathname === "/app/settings/model") {
    return "模型设置";
  }
  if (pathname === "/app/tasks/new") {
    return "新建任务";
  }
  if (/^\/app\/tasks\/[^/]+\/edit$/.test(pathname)) {
    return "编辑草稿";
  }
  if (/^\/app\/tasks\/[^/]+\/review$/.test(pathname)) {
    return "结果审查";
  }
  return "Migration Agent";
}

export function WorkspaceLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const isNarrow = useMediaQuery("(max-width: 1023px)");
  const { tasks, loading, error, refresh: refreshTasks } = useTaskList();
  const { configured, modelName } = useModelSettings();
  const { configured: tokenConfigured } = useAccessToken();

  const [collapsed, setCollapsed] = usePersistentState(
    "ma.sidebar",
    false,
    (value): value is boolean => typeof value === "boolean",
  );
  const [narrowOpen, setNarrowOpen] = useState(false);
  const [tokenOpen, setTokenOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<TaskSummary | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    setNarrowOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    const handler = () => setTokenOpen(true);
    window.addEventListener(OPEN_TOKEN_DIALOG_EVENT, handler);
    return () => window.removeEventListener(OPEN_TOKEN_DIALOG_EVENT, handler);
  }, []);

  const handleDeleteConfirm = async () => {
    if (!deleteTarget || deleting) {
      return;
    }
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteDraft(deleteTarget.id);
      if (location.pathname.includes(deleteTarget.id)) {
        navigate("/app");
      }
      setDeleteTarget(null);
      await refreshTasks();
    } catch (caught) {
      if (caught instanceof ApiClientError && caught.status === 404) {
        if (location.pathname.includes(deleteTarget.id)) {
          navigate("/app");
        }
        setDeleteTarget(null);
        await refreshTasks();
      } else if (caught instanceof ApiClientError && caught.code === "task_not_deletable") {
        setDeleteError("该任务已开始或已完成，无法删除。");
        await refreshTasks();
      } else {
        setDeleteError(caught instanceof Error ? caught.message : "删除草稿失败");
      }
    } finally {
      setDeleting(false);
    }
  };

  const closeDrawer = useCallback(() => setNarrowOpen(false), []);

  const sidebar = (
    <Sidebar
      tasks={tasks}
      loading={loading}
      error={error}
      onRetry={() => void refreshTasks()}
      collapsed={collapsed}
      isNarrow={isNarrow}
      configured={configured}
      modelName={modelName}
      tokenConfigured={tokenConfigured}
      onToggleCollapsed={() => setCollapsed((prev) => !prev)}
      onCloseDrawer={closeDrawer}
      onNewTask={() => navigate("/app/tasks/new")}
      onEditTask={(task) => navigate(`/app/tasks/${task.id}/edit`)}
      onDeleteTask={(task) => {
        setDeleteError(null);
        setDeleteTarget(task);
      }}
      onOpenToken={() => setTokenOpen(true)}
      onNavigate={closeDrawer}
    />
  );

  const chrome = useMemo<WorkspaceChromeValue>(
    () => ({
      isNarrow,
      openSidebar: () => setNarrowOpen(true),
      refreshTasks,
    }),
    [isNarrow, refreshTasks],
  );

  const isTaskWorkspace =
    /^\/app\/tasks\/(?!new$)[^/]+$/.test(location.pathname) &&
    !location.pathname.endsWith("/review");
  const showNarrowTopBar = isNarrow && !isTaskWorkspace;

  return (
    <WorkspaceChromeContext.Provider value={chrome}>
      <TooltipProvider delayDuration={300}>
        <div className="flex h-screen w-screen overflow-hidden bg-bg text-ink">
          {isNarrow ? (
            <MobileDrawer
              open={narrowOpen}
              onOpenChange={setNarrowOpen}
              side="left"
              title="任务列表"
              widthClass="w-[min(280px,85vw)]"
            >
              {sidebar}
            </MobileDrawer>
          ) : (
            sidebar
          )}

          <main className="min-w-0 flex-1 overflow-hidden">
            {showNarrowTopBar ? (
              <div className="flex h-full flex-col">
                <WorkspaceTopBar
                  title={narrowTitle(location.pathname)}
                  onOpenSidebar={() => setNarrowOpen(true)}
                />
                <div className="min-h-0 flex-1 overflow-hidden">
                  <Outlet />
                </div>
              </div>
            ) : (
              <Outlet />
            )}
          </main>

          <AccessTokenDialog open={tokenOpen} onClose={() => setTokenOpen(false)} />

          <Modal
            open={Boolean(deleteTarget)}
            onClose={() => {
              if (!deleting) {
                setDeleteTarget(null);
                setDeleteError(null);
              }
            }}
            title="删除草稿任务？"
          >
            <p className="text-[13px] leading-6 text-ink2">
              确认删除草稿「{deleteTarget?.title}」？删除后任务配置与对话记录不可恢复。
            </p>
            {deleteError ? <p className="mt-2 text-[12.5px] text-danger">{deleteError}</p> : null}
            <div className="mt-5 flex justify-end gap-2">
              <Button
                variant="secondary"
                disabled={deleting}
                onClick={() => {
                  setDeleteTarget(null);
                  setDeleteError(null);
                }}
              >
                取消
              </Button>
              <Button variant="danger" loading={deleting} onClick={() => void handleDeleteConfirm()}>
                删除
              </Button>
            </div>
          </Modal>
        </div>
      </TooltipProvider>
    </WorkspaceChromeContext.Provider>
  );
}
