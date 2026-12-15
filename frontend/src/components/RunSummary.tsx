import { Link } from "react-router";

import type { RunDetail } from "../api/types";
import { StatusTag } from "./StatusTag";
import { formatTimestamp, shortId } from "../utils/format";
import "./RunSummary.css";

interface RunSummaryProps {
  run: RunDetail;
  taskId: string;
  artifactsCount: number;
}

function sourceState(value: boolean | null): string {
  if (value === true) {
    return "未改变";
  }
  if (value === false) {
    return "已改变";
  }
  return "—";
}

function usageValue(usage: Record<string, unknown> | null, key: string): string {
  if (!usage) {
    return "—";
  }
  const value = usage[key];
  return typeof value === "number" || typeof value === "string" ? String(value) : "—";
}

export function RunSummary({ run, taskId, artifactsCount }: RunSummaryProps) {
  const failure =
    run.status === "failed" || Boolean(run.error_code || run.error_message);
  const finished = run.status === "succeeded" || run.status === "failed";

  return (
    <section className="run-summary" aria-labelledby="run-summary-title">
      <div className="run-summary__head">
        <div>
          <p className="run-summary__kicker mono">Run / {shortId(run.id)}</p>
          <h2 id="run-summary-title" className="run-summary__title">
            运行状态
          </h2>
          <div className="run-summary__status" data-testid="run-status">
            <StatusTag status={run.status} />
          </div>
        </div>
        <div className="run-summary__links">
          {finished ? (
            <Link
              className="button-link button-link--primary"
              to={`/tasks/${taskId}/review?run=${run.id}`}
            >
              结果审查
            </Link>
          ) : null}
          <Link className="text-link" to="/tasks">
            返回任务列表
          </Link>
        </div>
      </div>

      {failure ? (
        <div className="run-failure" role="alert">
          <p className="run-failure__title">运行失败</p>
          <dl className="run-failure__facts">
            {run.error_code ? (
              <div>
                <dt className="mono">错误码</dt>
                <dd className="mono">{run.error_code}</dd>
              </div>
            ) : null}
            {run.stop_reason ? (
              <div>
                <dt className="mono">停止原因</dt>
                <dd className="mono">{run.stop_reason}</dd>
              </div>
            ) : null}
            {run.error_message ? (
              <div>
                <dt className="mono">错误信息</dt>
                <dd>{run.error_message}</dd>
              </div>
            ) : null}
          </dl>
          <div className="run-failure__actions">
            <Link className="button-link" to={`/tasks/new?from=${taskId}`}>
              新建任务（预填当前配置）
            </Link>
          </div>
        </div>
      ) : run.stop_reason ? (
        <p className="run-summary__stop">
          停止原因 <span className="mono">{run.stop_reason}</span>
        </p>
      ) : null}

      <dl className="run-summary__grid">
        <div>
          <dt>任务 ID</dt>
          <dd className="mono">{taskId}</dd>
        </div>
        <div>
          <dt>线程 ID</dt>
          <dd className="mono">{run.thread_id}</dd>
        </div>
        <div>
          <dt>工作区</dt>
          <dd className="mono run-summary__wrap">{run.workspace_path}</dd>
        </div>
        <div>
          <dt>源仓库状态</dt>
          <dd>{sourceState(run.source_unchanged)}</dd>
        </div>
        <div>
          <dt>开始 / 结束</dt>
          <dd className="mono">
            {formatTimestamp(run.started_at)} → {formatTimestamp(run.finished_at)}
          </dd>
        </div>
        <div>
          <dt>恢复次数</dt>
          <dd className="mono">{run.recovery_attempts}</dd>
        </div>
        <div>
          <dt>下次可重排</dt>
          <dd className="mono">{formatTimestamp(run.recovery_not_before)}</dd>
        </div>
        <div>
          <dt>产物</dt>
          <dd className="mono">{artifactsCount} 项</dd>
        </div>
        <div>
          <dt>模型 / 工具调用</dt>
          <dd className="mono">
            {usageValue(run.usage, "model_calls")} / {usageValue(run.usage, "tool_calls")}
          </dd>
        </div>
        <div>
          <dt>总 Token</dt>
          <dd className="mono">{usageValue(run.usage, "total_tokens")}</dd>
        </div>
        <div>
          <dt>检查点</dt>
          <dd className="mono">{run.result_checkpoint ? shortId(run.result_checkpoint) : "—"}</dd>
        </div>
        <div>
          <dt>创建时间</dt>
          <dd className="mono">{formatTimestamp(run.created_at)}</dd>
        </div>
      </dl>
    </section>
  );
}
