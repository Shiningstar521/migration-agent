import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import { ChatPanel } from "../components/chat/ChatPanel";
import { EventPanel } from "../components/events/EventPanel";
import { MobileDrawer } from "../components/layout/MobileDrawer";
import { TaskTopBar } from "../components/layout/TaskTopBar";
import { useWorkspaceChrome } from "../components/layout/WorkspaceLayout";
import { ReviewOverlay } from "../components/review/ReviewOverlay";
import { Alert, Spinner } from "../components/ui";
import { useChatStream } from "../hooks/useChatStream";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { useRunEventStream } from "../hooks/useRunEventStream";
import { useTaskWorkspace } from "../hooks/useTaskWorkspace";
import { errorMessage } from "../lib/api";
import { downloadArtifact } from "../lib/download";
import { selectReviewRun } from "../lib/reviewRun";

export function TaskWorkspacePage() {
  const { taskId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { openSidebar, refreshTasks } = useWorkspaceChrome();
  const isNarrow = useMediaQuery("(max-width: 1023px)");
  const [eventsOpen, setEventsOpen] = useState(false);
  const id = taskId ?? "";
  const runQuery = searchParams.get("run");
  const reviewOpen = searchParams.get("review") === "1";

  const workspace = useTaskWorkspace(id, runQuery, () => void refreshTasks());
  const chat = useChatStream(id);
  const {
    task: loadedTask,
    runs,
    run,
    events,
    review,
    reviewError,
    refreshRun,
    runMissing,
    loading,
    pageError,
    actionError,
    busy,
    streamActive,
    latestEventId,
    handleStreamEvent,
  } = workspace;

  useRunEventStream({
    runId: run?.id ?? null,
    initialCursor: latestEventId,
    active: streamActive,
    onEvent: handleStreamEvent,
    onClosed: refreshRun,
  });

  const task = loadedTask && loadedTask.id === id ? loadedTask : null;
  const reviewTarget = selectReviewRun(runs, runQuery);
  const reviewRunId = reviewTarget.run?.id ?? null;
  const status = run?.status ?? task?.status ?? "pending";
  const blockedNotice =
    (location.state as { editBlockedNotice?: string } | null)?.editBlockedNotice ?? null;
  const exportScopeKey = `${id}:${reviewRunId ?? ""}`;
  const [exportErrorState, setExportErrorState] = useState<{
    scope: string;
    message: string;
  } | null>(null);
  const exportError =
    exportErrorState && exportErrorState.scope === exportScopeKey ? exportErrorState.message : null;

  useEffect(() => {
    if (isNarrow && reviewOpen && task && reviewRunId) {
      navigate(`/app/tasks/${task.id}/review?run=${encodeURIComponent(reviewRunId)}`, {
        replace: true,
      });
    }
  }, [isNarrow, reviewOpen, task, reviewRunId, navigate]);

  const openReview = () => {
    if (!task || !reviewRunId) {
      return;
    }
    if (isNarrow) {
      navigate(`/app/tasks/${task.id}/review?run=${encodeURIComponent(reviewRunId)}`);
      return;
    }
    const next = new URLSearchParams(searchParams);
    next.set("review", "1");
    setSearchParams(next, { replace: true });
  };

  const closeReview = () => {
    const next = new URLSearchParams(searchParams);
    next.delete("review");
    setSearchParams(next, { replace: true });
  };

  const handleExport = async () => {
    if (!reviewRunId) {
      return;
    }
    setExportErrorState(null);
    try {
      await downloadArtifact(reviewRunId, "diff", "agent.diff");
    } catch (caught) {
      setExportErrorState({
        scope: exportScopeKey,
        message: errorMessage(caught, "导出补丁失败"),
      });
    }
  };

  const handleStart = async (description: string): Promise<boolean> => {
    const started = await workspace.startDraft(description);
    if (started && searchParams.has("run")) {
      const next = new URLSearchParams(searchParams);
      next.delete("run");
      setSearchParams(next, { replace: true });
    }
    return started;
  };

  if (loading && !task) {
    return (
      <div className="flex h-full items-center justify-center gap-2 text-sm text-ink3">
        <Spinner /> 加载任务详情…
      </div>
    );
  }

  if (pageError && !task) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <Alert tone="danger" className="max-w-md">
          {pageError}
        </Alert>
        <Link
          to="/app"
          className="mt-2 rounded-xl bg-accent px-4 py-2 text-sm font-medium text-bg transition-colors hover:bg-accent-hover"
        >
          返回工作区
        </Link>
      </div>
    );
  }

  if (!task) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <p className="text-2xl font-semibold tracking-tight text-ink">任务不存在</p>
        <p className="text-sm text-ink2">这个任务可能已被删除，或者链接有误。</p>
        <Link
          to="/app"
          className="mt-2 rounded-xl bg-accent px-4 py-2 text-sm font-medium text-bg transition-colors hover:bg-accent-hover"
        >
          返回工作区
        </Link>
      </div>
    );
  }

  return (
    <div className="flex h-full min-w-0">
      <section className="flex min-w-0 flex-1 flex-col">
        <TaskTopBar
          title={task.title}
          status={status}
          isNarrow={isNarrow}
          source={task.source}
          updatedAt={task.updatedAt}
          eventCount={events.length}
          onOpenSidebar={openSidebar}
          onOpenEvents={() => setEventsOpen(true)}
        />

        <ChatPanel
          task={task}
          run={run}
          messages={chat.messages}
          messagesLoading={chat.loading}
          messagesHasMore={chat.hasMore}
          loadingEarlier={chat.loadingEarlier}
          onLoadEarlier={() => void chat.loadEarlier()}
          streaming={chat.streaming}
          chatError={chat.error}
          onSend={chat.send}
          onStop={chat.stop}
          review={review}
          reviewError={reviewError}
          onRetryReview={refreshRun}
          busy={busy}
          actionError={actionError}
          onOpenSettings={() => navigate("/app/settings/model")}
          onApprove={workspace.approve}
          onReject={workspace.reject}
          onPause={workspace.pause}
          onResume={workspace.resume}
          onCancel={workspace.cancel}
          onBudgetTopup={workspace.topupBudget}
          onRedeliver={workspace.resume}
          onStart={handleStart}
          onOpenReview={openReview}
          onExport={() => void handleExport()}
          runMissing={runMissing}
          pageError={pageError}
          blockedNotice={blockedNotice}
          exportError={exportError}
        />
      </section>

      {!isNarrow ? (
        <EventPanel status={status} events={events} onOpenReview={openReview} />
      ) : null}

      {isNarrow ? (
        <MobileDrawer
          open={eventsOpen}
          onOpenChange={setEventsOpen}
          side="right"
          title="执行事件"
          widthClass="w-[min(360px,92vw)]"
        >
          <EventPanel
            status={status}
            events={events}
            variant="drawer"
            onOpenReview={() => {
              setEventsOpen(false);
              openReview();
            }}
            onClose={() => setEventsOpen(false)}
          />
        </MobileDrawer>
      ) : null}

      <ReviewOverlay
        open={reviewOpen && Boolean(reviewRunId)}
        runId={reviewRunId}
        onClose={closeReview}
      />
    </div>
  );
}
