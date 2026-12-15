import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Modal } from "antd";
import { Link, useParams, useSearchParams } from "react-router";

import { cancelRun, confirmRun, getRun, getTask, listEvents, resumeRun } from "../api/endpoints";
import type { ArtifactModel, EventModel, RunDetail, RunListItem, TaskModel } from "../api/types";
import { EventTimeline } from "../components/EventTimeline";
import { PlanCard } from "../components/PlanCard";
import { RunSummary } from "../components/RunSummary";
import { useRunEventStream } from "../hooks/useRunEventStream";
import { formatTimestamp, shortId } from "../utils/format";
import { availableRunActions } from "../utils/runActions";
import "./TaskDetailPage.css";

// oxlint-disable-next-line react/only-export-components
export { availableRunActions };

type BusyAction = "approve" | "reject" | "cancel" | "resume";
const ACTIVE_STATUSES = new Set(["queued", "running", "awaiting_confirmation"]);
const POLLING_STATUSES = new Set([...ACTIVE_STATUSES, "interrupted"]);

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

function sortUnique(events: EventModel[]): EventModel[] {
  const map = new Map<number, EventModel>();
  for (const event of events) {
    map.set(event.id, event);
  }
  return [...map.values()].sort((left, right) => left.id - right.id);
}

function latestId(events: EventModel[]): number {
  return events.reduce((max, event) => Math.max(max, event.id), 0);
}

function pickRun(runs: RunListItem[], runQuery: string | null): RunListItem | null {
  if (runQuery) {
    const selected = runs.find((item) => item.id === runQuery);
    if (selected) {
      return selected;
    }
  }
  return runs.length > 0 ? runs[runs.length - 1] : null;
}

export function TaskDetailPage() {
  const { taskId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const runQuery = searchParams.get("run");
  const [task, setTask] = useState<TaskModel | null>(null);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [artifacts, setArtifacts] = useState<ArtifactModel[]>([]);
  const [events, setEvents] = useState<EventModel[]>([]);
  const [cursor, setCursor] = useState(0);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<BusyAction | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const requestSeq = useRef(0);
  const activeRunIdRef = useRef<string | null>(null);
  const actionLockRef = useRef(false);
  const debounceRef = useRef<number | null>(null);

  const refreshRun = useCallback(async (targetRunId: string) => {
    try {
      const status = await getRun(targetRunId);
      if (activeRunIdRef.current !== targetRunId) {
        return;
      }
      setRun(status.run);
      setArtifacts(status.artifacts);
    } catch (error) {
      if (activeRunIdRef.current === targetRunId) {
        setActionError(messageOf(error, "刷新运行状态失败"));
      }
    }
  }, []);

  useEffect(() => {
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    let active = true;
    const load = async () => {
      setLoading(true);
      setPageError(null);
      setActionError(null);
      try {
        const response = await getTask(taskId);
        if (!active || seq !== requestSeq.current) {
          return;
        }
        setTask(response.task);
        const selected = pickRun(response.runs, runQuery);
        if (!selected) {
          activeRunIdRef.current = null;
          setRun(null);
          setArtifacts([]);
          setEvents([]);
          setCursor(0);
          return;
        }
        activeRunIdRef.current = selected.id;
        const [status, history] = await Promise.all([
          getRun(selected.id),
          listEvents(selected.id, 0, 1000),
        ]);
        if (!active || seq !== requestSeq.current) {
          return;
        }
        const ordered = sortUnique(history.events);
        setRun(status.run);
        setArtifacts(status.artifacts);
        setEvents(ordered);
        setCursor(latestId(ordered));
      } catch (error) {
        if (active && seq === requestSeq.current) {
          setPageError(messageOf(error, "加载任务详情失败"));
        }
      } finally {
        if (active && seq === requestSeq.current) {
          setLoading(false);
        }
      }
    };
    void Promise.resolve().then(load);
    return () => {
      active = false;
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
        debounceRef.current = null;
      }
    };
  }, [runQuery, taskId]);

  const handleEvent = useCallback(
    (event: EventModel) => {
      setEvents((previous) => sortUnique([...previous, event]));
      setCursor((previous) => Math.max(previous, event.id));
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
      }
      const targetRunId = activeRunIdRef.current;
      debounceRef.current = window.setTimeout(() => {
        debounceRef.current = null;
        if (targetRunId) {
          void refreshRun(targetRunId);
        }
      }, 150);
    },
    [refreshRun],
  );

  const streamActive = Boolean(run && ACTIVE_STATUSES.has(run.status));
  const pollable = Boolean(run && POLLING_STATUSES.has(run.status));
  const pollRunId = run?.id ?? null;

  const { restart: restartStream } = useRunEventStream({
    runId: run?.id ?? null,
    cursor,
    active: streamActive,
    onEvent: handleEvent,
    onRun: (nextRun) => {
      if (nextRun.id === activeRunIdRef.current) {
        setRun(nextRun);
      }
    },
    getRunStatus: async () => {
      const id = activeRunIdRef.current;
      if (!id) {
        throw new Error("没有选中运行记录");
      }
      return (await getRun(id)).run;
    },
    fetchEvents: async (afterId) => {
      const id = activeRunIdRef.current;
      if (!id) {
        return [];
      }
      return (await listEvents(id, afterId, 1000)).events;
    },
  });

  useEffect(() => {
    if (!pollRunId || !pollable) {
      return;
    }
    const timer = window.setInterval(() => {
      void refreshRun(pollRunId);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [pollRunId, pollable, refreshRun]);

  const runAction = async (
    action: BusyAction,
    work: () => Promise<{ restartStream?: boolean } | void>,
  ) => {
    if (!run || actionLockRef.current) {
      return;
    }
    actionLockRef.current = true;
    setBusyAction(action);
    setActionError(null);
    try {
      const result = await work();
      await refreshRun(run.id);
      if (result?.restartStream) {
        restartStream();
      }
    } catch (error) {
      setActionError(messageOf(error, "操作失败"));
      await refreshRun(run.id);
    } finally {
      actionLockRef.current = false;
      setBusyAction(null);
    }
  };

  const approve = () => {
    if (!run) return;
    void runAction("approve", async () => {
      const response = await confirmRun(run.id, true);
      return { restartStream: "enqueued" in response };
    });
  };
  const reject = () => {
    if (!run) return;
    void runAction("reject", async () => {
      await confirmRun(run.id, false);
    });
  };
  const resume = () => {
    if (!run) return;
    void runAction("resume", async () => {
      await resumeRun(run.id);
      return { restartStream: true };
    });
  };
  const confirmCancel = () => {
    if (!run) return;
    setCancelOpen(false);
    void runAction("cancel", async () => {
      await cancelRun(run.id);
    });
  };

  const actions = availableRunActions(run);
  const busy = busyAction !== null;
  const canWrite = actions.canCancel || actions.canResume;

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
            <p className="detail-empty__text">该任务还没有创建运行记录，请返回任务列表查看。</p>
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

      <Modal
        open={cancelOpen}
        title="取消迁移任务？"
        onCancel={() => {
          if (!busy) {
            setCancelOpen(false);
          }
        }}
        footer={
          <div className="detail-modal__footer">
            <Button
              autoInsertSpace={false}
              disabled={busy}
              onClick={() => setCancelOpen(false)}
            >
              返回
            </Button>
            <Button
              type="primary"
              danger
              autoInsertSpace={false}
              disabled={busy}
              onClick={confirmCancel}
            >
              {busyAction === "cancel" ? "正在取消…" : "确认取消"}
            </Button>
          </div>
        }
      >
        <p className="detail-modal__text">
          取消是任务级操作：worker 会在节点、模型或工具边界协作停止。任务副本中已经产生的修改会保留，源仓库保持只读。
        </p>
      </Modal>
    </section>
  );
}
