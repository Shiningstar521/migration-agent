import type { EventModel } from "../api/types";
import { formatTimestamp } from "../utils/format";
import "./EventTimeline.css";

const EVENT_LABELS: Record<string, string> = {
  task_created: "任务已创建",
  run_created: "运行已创建",
  run_claimed: "Worker 已认领",
  run_released: "运行已释放",
  plan_ready: "计划已生成",
  plan: "计划已生成",
  plan_approved: "计划已批准",
  plan_rejected: "计划已拒绝",
  plan_reconciled: "计划已对账回填",
  run_paused: "等待人工确认",
  run_start: "运行开始",
  run_end: "运行结束",
  run_finished: "运行结束",
  run_cancelled: "运行已取消",
  task_cancelled: "任务已取消",
  lease_expired: "执行租约过期",
  run_requeued: "运行已重新入队",
  run_recovered: "运行已恢复",
  recovery_failed: "恢复失败",
  model_response: "模型响应",
  tool_call: "工具调用",
  model_error: "模型错误",
  budget_stop: "预算停止",
  validation: "验收结果",
  graph: "图状态",
  checkpoint: "工作区检查点",
  workspace_checkpoint: "工作区检查点",
  start_checkpoint_recorded: "起始检查点已记录",
  confirmation: "人工确认",
  interrupt: "确认中断点",
  workspace_restored: "工作区已恢复",
  artifact_recorded: "产物已登记",
  artifact_updated: "产物已更新",
  artifact_record_error: "产物登记失败",
  finalize: "运行收尾",
  context_trimmed: "上下文已裁剪",
  model_truncated: "模型输出截断",
  turn_limit: "执行轮次上限",
  tool_failure_limit: "工具失败上限",
};

function eventLabel(type: string): string {
  return EVENT_LABELS[type] ?? type;
}

function eventSummary(event: EventModel): string | null {
  const payload = event.payload;
  for (const key of ["message", "summary", "reason", "stop_reason", "status", "error"]) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) {
      return value.trim();
    }
  }
  const plan = payload.plan;
  if (typeof plan === "object" && plan !== null && !Array.isArray(plan)) {
    const summary = (plan as Record<string, unknown>).summary;
    if (typeof summary === "string" && summary.trim()) {
      return summary.trim();
    }
  }
  return null;
}

export function EventTimeline({ events }: { events: EventModel[] }) {
  const ordered = [...events].sort((left, right) => left.id - right.id);

  if (ordered.length === 0) {
    return <p className="event-timeline__empty">暂无事件记录</p>;
  }

  return (
    <ol className="event-timeline" aria-label="运行事件时间线">
      {ordered.map((event) => {
        const summary = eventSummary(event);
        const label = eventLabel(event.type);
        return (
          <li
            className="event-timeline__item"
            data-testid="event-item"
            data-event-id={event.id}
            key={event.id}
          >
            <span className="event-timeline__seq mono">
              {String(event.id).padStart(3, "0")}
            </span>
            <time className="event-timeline__time mono" dateTime={event.created_at ?? undefined}>
              {formatTimestamp(event.created_at)}
            </time>
            <div className="event-timeline__body">
              <div className="event-timeline__head">
                <span className="event-timeline__label">{label}</span>
                {label !== event.type ? (
                  <code className="event-timeline__type mono">{event.type}</code>
                ) : null}
              </div>
              {summary ? <p className="event-timeline__summary">{summary}</p> : null}
              <details className="event-timeline__details">
                <summary>查看载荷</summary>
                <pre className="event-timeline__payload mono">
                  {JSON.stringify(event.payload, null, 2)}
                </pre>
              </details>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
