import type { PreflightResponse } from "../api/types";

const CHECK_LABELS: Record<string, string> = {
  db_status: "任务已处于终态，无法恢复",
  lease: "执行租约已过期，请等待自动对账",
  paused_recoverable: "暂停状态无法恢复",
  db_status_action: "当前状态不支持恢复",
  workspace: "任务工作区缺失或无效",
  initial_snapshot: "缺少初始快照产物",
  source_fingerprint: "缺少源仓库指纹产物",
  start_checkpoint: "起始检查点缺失或与工作区不一致",
  graph: "无法读取图检查点",
  graph_thread: "图检查点缺失",
  graph_interrupt: "计划确认中断点缺失",
  graph_resume: "执行检查点缺失",
  plan: "迁移计划缺失或不一致",
  recovery: "中断状态无法恢复",
  recovery_attempts: "恢复次数已耗尽",
};

const REASON_LABELS: Record<string, string> = {
  start_checkpoint_missing: "缺少起始检查点",
  workspace_missing: "任务工作区缺失",
  task_json_missing: "缺少任务元数据 task.json",
  initial_snapshot_missing: "缺少初始快照产物",
  source_fingerprint_missing: "缺少源仓库指纹产物",
  start_checkpoint_invalid: "起始检查点无效",
  graph_inspect_error: "无法读取图检查点",
  graph_checkpoint_missing: "图检查点缺失",
};

/** Translate backend preflight check names/reasons into concise Chinese. */
export function preflightErrorMessages(preflight: PreflightResponse | null): string[] {
  if (!preflight) {
    return [];
  }
  const checks = new Map(
    preflight.checks
      .filter((check) => typeof check.name === "string")
      .map((check) => [check.name as string, check]),
  );
  const messages: string[] = [];
  for (const name of preflight.errors) {
    if (name === "paused_recoverable") {
      const detail = checks.get(name)?.detail;
      const reason =
        detail && typeof detail === "object" && !Array.isArray(detail)
          ? (detail as Record<string, unknown>).reason
          : undefined;
      if (typeof reason === "string" && REASON_LABELS[reason]) {
        messages.push(`暂停状态无法恢复：${REASON_LABELS[reason]}`);
      } else {
        messages.push(CHECK_LABELS[name]);
      }
      continue;
    }
    messages.push(CHECK_LABELS[name] ?? name);
  }
  return messages;
}
