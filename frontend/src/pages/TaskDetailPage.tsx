import { useState } from "react";
import { Alert, Button } from "antd";
import { Link, useParams, useSearchParams } from "react-router";

import { CancelRunModal } from "../components/CancelRunModal";
import { EventTimeline } from "../components/EventTimeline";
import { PlanCard } from "../components/PlanCard";
import { RunSummary } from "../components/RunSummary";
import { useTaskDetail } from "../hooks/useTaskDetail";
import { formatTimestamp, shortId } from "../utils/format";
import { availableRunActions } from "../utils/runActions";
import "./TaskDetailPage.css";

// oxlint-disable-next-line react/only-export-components
export { availableRunActions };

export function TaskDetailPage() {
  const { taskId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const runQuery = searchParams.get("run");
  const [cancelOpen, setCancelOpen] = useState(false);
  const {
    task,
    run,
    artifacts,
    events,
    loading,
    pageError,
    actionError,
    busyAction,
    busy,
    actions,
    approve,
    reject,
    resume,
    cancel,
  } = useTaskDetail(taskId, runQuery);
  const canWrite = actions.canCancel || actions.canResume;

  const confirmCancel = () => {
    setCancelOpen(false);
    cancel();
  };

  return (
    <section className="page detail-page page-enter" aria-labelledby="detail-title">
      <header className="page-header">
        <div>
          <p className="page-kicker">
            <span className="page-kicker__index">03</span>
            Run dossier
          </p>
          <h1 id="detail-title" className="page-title">
            任务详情
          </h1>
          <p className="page-lead">
            {task
              ? `任务 ${shortId(task.id)} · 来源仓库 ${task.source_path}`
              : "查看迁移计划、执行事件与人工确认点。"}
          </p>
        </div>
        <dl className="page-meta" aria-label="运行摘要">
          <div className="page-meta__row">
            <dt className="page-meta__label">Run</dt>
            <dd className="page-meta__value">{run ? shortId(run.id) : "—"}</dd>
          </div>
          <div className="page-meta__row">
            <dt className="page-meta__label">Task</dt>
            <dd className="page-meta__value">{task ? shortId(task.id) : "—"}</dd>
          </div>
          <div className="page-meta__row">
            <dt className="page-meta__label">Updated</dt>
            <dd className="page-meta__value">
              {formatTimestamp(run?.finished_at ?? run?.created_at ?? null)}
            </dd>
          </div>
        </dl>
      </header>

      {loading ? (
        <div className="detail-loading" role="status" aria-live="polite">
          <span className="detail-loading__line skeleton-line" />
          <span className="detail-loading__line skeleton-line" />
          <p className="mono muted">正在加载运行记录…</p>
        </div>
      ) : pageError ? (
        <div className="detail-error">
          <Alert
            type="error"
            showIcon={false}
            title="无法加载任务详情"
            description={pageError}
          />
          <Link className="text-link" to="/tasks">
            返回任务列表
          </Link>
        </div>
      ) : !task || !run ? (
        <div className="detail-empty">
          <span className="detail-empty__index" aria-hidden="true">
            00
          </span>
          <div>
            <h2 className="detail-empty__title">尚无运行记录</h2>
            <p className="detail-empty__text">
              该任务还没有创建运行记录，请返回任务列表查看。
            </p>
            <Link className="button-link" to="/tasks">
              返回任务列表
            </Link>
          </div>
        </div>
      ) : (
        <div className="detail-content">
          <RunSummary run={run} taskId={task.id} artifactsCount={artifacts.length} />

          {actionError ? (
            <Alert
              className="detail-alert"
              type="error"
              showIcon={false}
              title="操作失败"
              description={actionError}
            />
          ) : null}

          {canWrite ? (
            <div className="detail-actions" data-testid="run-actions">
              {actions.canResume ? (
                <Button
                  type="primary"
                  autoInsertSpace={false}
                  disabled={busy}
                  onClick={resume}
                >
                  {busyAction === "resume" ? "正在恢复…" : "恢复运行"}
                </Button>
              ) : null}
              {actions.canCancel ? (
                <Button
                  autoInsertSpace={false}
                  disabled={busy}
                  onClick={() => setCancelOpen(true)}
                >
                  {busyAction === "cancel" ? "正在取消…" : "取消任务"}
                </Button>
              ) : null}
              {busyAction ? (
                <span className="detail-actions__note mono">正在提交操作…</span>
              ) : null}
            </div>
          ) : null}

          {run.plan ? (
            <PlanCard
              plan={run.plan}
              canConfirm={actions.canConfirm}
              busy={busy}
              onApprove={approve}
              onReject={reject}
            />
          ) : null}

          <section className="detail-events" aria-labelledby="events-title">
            <div className="detail-events__head">
              <div>
                <p className="detail-events__kicker mono">Event log / SSE</p>
                <h2 id="events-title" className="detail-events__title">
                  执行事件
                </h2>
              </div>
              <span className="detail-events__count mono">{events.length} 条记录</span>
            </div>
            <div data-testid="event-timeline">
              <EventTimeline events={events} />
            </div>
          </section>
        </div>
      )}

      <CancelRunModal
        open={cancelOpen}
        busy={busy}
        cancelling={busyAction === "cancel"}
        onClose={() => setCancelOpen(false)}
        onConfirm={confirmCancel}
      />
    </section>
  );
}
