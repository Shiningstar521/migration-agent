import type { TaskEvent } from "../api/types";

export const EVENT_LABELS: Record<string, string> = {
  task_created: "任务已创建",
  task_cancelled: "任务已取消",
  run_created: "运行已创建",
  run_queued: "运行已排队",
  run_claimed: "Worker 已认领",
  run_released: "运行已释放",
  run_start: "运行开始",
  run_end: "运行结束",
  run_finished: "运行结束",
  run_stopped: "运行已停止",
  analysis_completed: "静态分析完成",
  context_selected: "上下文选择完成",
  plan_ready: "迁移计划已生成",
  plan: "迁移计划已生成",
  plan_created: "迁移计划已生成",
  plan_reconciled: "计划已对账回填",
  plan_approved: "计划已批准",
  plan_rejected: "计划被拒绝",
  // Historical name: backend status_override awaiting_confirmation writes run_paused.
  run_paused: "等待人工确认",
  run_pause_requested: "请求暂停",
  run_paused_by_user: "任务已暂停",
  run_resumed_by_user: "任务已继续",
  run_resume_dispatch_failed: "继续投递失败",
  run_cancelled: "运行已取消",
  run_requeued: "运行已重新入队",
  run_recovered: "运行已恢复",
  lease_expired: "执行租约过期",
  recovery_failed: "恢复失败",
  start_dispatch_failed: "启动投递失败",
  tool_call: "工具调用",
  tool_called: "工具调用",
  model_response: "模型响应",
  model_called: "模型调用",
  model_error: "模型错误",
  model_truncated: "模型输出截断",
  validation: "验收结果",
  validation_started: "独立验收开始",
  validation_passed: "独立验收通过",
  validation_error: "验收异常",
  checkpoint_error: "检查点错误",
  service_error: "服务错误",
  confirmation: "人工确认",
  interrupt: "确认中断点",
  graph: "图状态",
  checkpoint: "工作区检查点",
  workspace_checkpoint: "工作区检查点",
  start_checkpoint_recorded: "起始检查点已记录",
  workspace_restored: "工作区已恢复",
  budget_stop: "预算耗尽",
  context_trimmed: "上下文已裁剪",
  turn_limit: "执行轮次上限",
  tool_failure_limit: "工具失败上限",
  artifact_recorded: "产物已登记",
  artifact_updated: "产物已更新",
  artifact_record_error: "产物登记失败",
  finalize: "运行收尾",
  chat_message: "对话消息",
};

export function eventLabel(type: string): string {
  return EVENT_LABELS[type] ?? type;
}

const STATUS_LABELS: Record<string, string> = {
  success: "成功",
  succeeded: "成功",
  failed: "失败",
  failure: "失败",
  cancelled: "已取消",
  paused: "已暂停",
  interrupted: "已中断",
  starting: "启动中",
  executing: "执行中",
  awaiting_confirmation: "等待人工确认",
  planned: "计划待确认",
  plan_rejected: "计划被拒绝",
  plan_format_error: "计划格式错误",
  model_format_error: "模型输出格式错误",
  confirmation_error: "确认失败",
  budget_exhausted: "预算耗尽",
  budget_topup: "预算耗尽",
  model_unavailable: "模型连接中断",
  tool_failure: "工具失败",
  model_error: "模型错误",
  context_limit: "上下文超限",
  validation_failed: "验收未通过",
  validation_passed: "验收通过",
  validation_error: "验收异常",
  validation_timeout: "验收超时",
  validation_environment_unavailable: "验证环境不可用",
  restore_failed: "测试环境恢复失败",
  max_repair_rounds: "达到最大修复轮次",
  repairing: "修复中",
  turn_limit: "达到执行轮次上限",
  tool_failure_limit: "达到工具失败上限",
  model_call_limit: "达到模型调用上限",
  tool_call_limit: "达到工具调用上限",
  token_limit: "达到 Token 预算",
  time_limit: "达到时间上限",
  lease_lost: "租约丢失",
  recovery_unavailable: "恢复不可用",
  recovery_exhausted: "恢复次数耗尽",
  preflight_failed: "预检未通过",
  workspace_error: "工作区异常",
  service_error: "服务内部错误",
  model_not_configured: "模型未配置",
  tool_loop_limit: "工具调用循环",
  run_not_resumable: "运行不可恢复",
  run_not_queued: "运行未排队",
  invalid_artifact: "产物无效",
  unknown: "未知状态",
};

export function statusLabel(token: string): string {
  if (token.startsWith("budget_topup:")) {
    const reason = token.slice("budget_topup:".length).trim();
    return `预算耗尽（${STATUS_LABELS[reason] ?? reason}）`;
  }
  return STATUS_LABELS[token] ?? token;
}

function statusSuffix(status: string, stopReason: unknown): string {
  if (typeof stopReason !== "string" || !stopReason.trim() || stopReason === status) {
    return "";
  }
  return ` / ${statusLabel(stopReason.trim())}`;
}

function stringField(payload: Record<string, unknown>, keys: string[]): string | null {
  for (const key of keys) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) {
      return value.trim();
    }
    if (typeof value === "number" || typeof value === "boolean") {
      return `${key}: ${String(value)}`;
    }
  }
  return null;
}

/** Derive a readable Chinese summary from the backend event payload. */
export function eventSummary(event: Pick<TaskEvent, "type" | "payload">): string {
  const payload = event.payload;
  if (event.type === "run_finished" || event.type === "run_end") {
    const status = typeof payload.status === "string" ? payload.status.trim() : "";
    if (status) {
      return `运行结束：${statusLabel(status)}${statusSuffix(status, payload.stop_reason)}`;
    }
    if (typeof payload.stop_reason === "string" && payload.stop_reason.trim()) {
      return `运行结束：${statusLabel(payload.stop_reason.trim())}`;
    }
  }
  if (event.type === "finalize") {
    const status = typeof payload.status === "string" ? payload.status.trim() : "";
    if (status) {
      return `运行收尾：${statusLabel(status)}${statusSuffix(status, payload.stop_reason)}`;
    }
    return "运行收尾";
  }
  if (event.type === "run_start") {
    return "worker 开始执行任务";
  }
  if (event.type === "model_response") {
    const node = typeof payload.node === "string" ? `（${payload.node}）` : "";
    const calls = Array.isArray(payload.tool_calls) ? payload.tool_calls.length : 0;
    return calls > 0 ? `模型响应${node} · ${calls} 个工具调用` : `模型响应${node}`;
  }
  if (
    event.type === "checkpoint" ||
    event.type === "workspace_checkpoint" ||
    event.type === "start_checkpoint_recorded"
  ) {
    const checkpoint =
      typeof payload.checkpoint === "string" ? payload.checkpoint.trim().slice(0, 10) : "";
    if (checkpoint) {
      return `工作区检查点 ${checkpoint}`;
    }
    return event.type === "start_checkpoint_recorded" ? "起始检查点已记录" : "工作区检查点已保存";
  }
  if (event.type === "plan_ready" || event.type === "plan" || event.type === "plan_reconciled") {
    const plan = payload.plan;
    if (plan && typeof plan === "object" && !Array.isArray(plan)) {
      const summary = (plan as Record<string, unknown>).summary;
      if (typeof summary === "string" && summary.trim()) {
        return summary.trim();
      }
    }
  }
  if (event.type === "plan_approved") {
    return "用户批准了迁移计划";
  }
  if (event.type === "plan_rejected") {
    return "用户拒绝了迁移计划";
  }
  if (event.type === "run_pause_requested") {
    return "用户请求暂停任务";
  }
  if (event.type === "run_paused_by_user") {
    return "任务已暂停，检查点已保存";
  }
  if (event.type === "run_resumed_by_user") {
    const action = typeof payload.action === "string" ? payload.action : "";
    return action === "start" ? "任务已恢复，重新开始执行" : "任务已继续，检查点已恢复";
  }
  if (event.type === "run_resume_dispatch_failed") {
    return "继续投递失败";
  }
  if (event.type === "run_paused") {
    return "等待人工确认";
  }
  if (event.type === "run_stopped") {
    const reason = typeof payload.reason === "string" ? payload.reason.trim() : "";
    return reason ? `运行已停止：${statusLabel(reason)}` : "运行已停止";
  }
  if (event.type === "run_cancelled" || event.type === "task_cancelled") {
    const reason = typeof payload.reason === "string" ? `（${payload.reason}）` : "";
    return `${event.type === "task_cancelled" ? "任务已取消" : "运行已取消"}${reason}`;
  }
  if (event.type === "lease_expired") {
    return "执行租约过期，运行已中断";
  }
  if (event.type === "validation" || event.type === "validation_passed") {
    const passed = payload.passed;
    const returncode = payload.returncode;
    if (passed === true) {
      return typeof returncode === "number" ? `独立验收通过（返回码 ${returncode}）` : "独立验收通过";
    }
    if (passed === false) {
      return typeof returncode === "number" ? `独立验收未通过（返回码 ${returncode}）` : "独立验收未通过";
    }
  }
  if (event.type === "artifact_recorded" || event.type === "artifact_updated") {
    const kind = typeof payload.kind === "string" ? payload.kind : "";
    return kind ? `产物：${kind}` : "产物已登记";
  }
  if (event.type === "budget_stop") {
    const node = typeof payload.node === "string" ? payload.node : "";
    return node ? `预算耗尽（${node}）` : "预算耗尽";
  }
  if (event.type === "tool_call" || event.type === "tool_called") {
    const tool = typeof payload.tool === "string" ? payload.tool : "";
    const path = typeof payload.path === "string" ? payload.path : "";
    return [tool, path].filter(Boolean).join(" → ") || "工具调用";
  }
  // Generic fallback for events without a tailored summary (errors, messages, etc.).
  const direct = stringField(payload, ["message", "summary", "reason", "stop_reason", "error"]);
  if (direct) {
    return direct;
  }
  return "";
}
