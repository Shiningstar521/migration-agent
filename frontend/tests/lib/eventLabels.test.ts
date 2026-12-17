import { describe, expect, it } from "vitest";

import { eventLabel, eventSummary } from "../../src/lib/eventLabels";

describe("eventLabels", () => {
  it("keeps run_paused as the historical awaiting-confirmation label", () => {
    expect(eventLabel("run_paused")).toBe("等待人工确认");
  });

  it("labels pause/resume events independently", () => {
    expect(eventLabel("run_pause_requested")).toBe("请求暂停");
    expect(eventLabel("run_paused_by_user")).toBe("任务已暂停");
    expect(eventLabel("run_resumed_by_user")).toBe("任务已继续");
    expect(eventLabel("run_resume_dispatch_failed")).toBe("继续投递失败");
  });

  it("labels validation and service error events", () => {
    expect(eventLabel("validation_error")).toBe("验收异常");
    expect(eventLabel("checkpoint_error")).toBe("检查点错误");
    expect(eventLabel("service_error")).toBe("服务错误");
  });

  it("falls back to the raw event type for unknown events", () => {
    expect(eventLabel("custom_future_event")).toBe("custom_future_event");
  });

  it("derives summaries from common payload fields", () => {
    expect(eventSummary({ type: "plan_ready", payload: { plan: { summary: "迁移计划" } } })).toBe(
      "迁移计划",
    );
    expect(eventSummary({ type: "run_finished", payload: { status: "succeeded", stop_reason: "validation_passed" } })).toBe(
      "运行结束：成功 / 验收通过",
    );
    expect(eventSummary({ type: "run_paused_by_user", payload: {} })).toBe(
      "任务已暂停，检查点已保存",
    );
    expect(
      eventSummary({ type: "run_paused_by_user", payload: { reason: "paused", usage: {} } }),
    ).toBe("任务已暂停，检查点已保存");
    expect(
      eventSummary({ type: "budget_stop", payload: { node: "execute", reason: "model_call_limit" } }),
    ).toBe("预算耗尽（execute）");
    expect(eventSummary({ type: "run_stopped", payload: { reason: "cancelled" } })).toBe(
      "运行已停止：已取消",
    );
    expect(eventSummary({ type: "run_stopped", payload: { reason: "paused" } })).toBe(
      "运行已停止：已暂停",
    );
    expect(
      eventSummary({
        type: "run_paused",
        payload: { status: "awaiting_confirmation", stop_reason: "awaiting_confirmation" },
      }),
    ).toBe("等待人工确认");
    expect(
      eventSummary({ type: "service_error", payload: { message: "连接超时" } }),
    ).toBe("连接超时");
    expect(eventSummary({ type: "tool_call", payload: { tool: "apply_patch", path: "a.py" } })).toBe(
      "apply_patch → a.py",
    );
    expect(eventSummary({ type: "run_start", payload: {} })).toBe("worker 开始执行任务");
    expect(
      eventSummary({ type: "run_end", payload: { status: "paused", stop_reason: "paused" } }),
    ).toBe("运行结束：已暂停");
    expect(
      eventSummary({ type: "finalize", payload: { status: "succeeded", stop_reason: "validation_passed" } }),
    ).toBe("运行收尾：成功 / 验收通过");
    expect(
      eventSummary({ type: "finalize", payload: { status: "success", stop_reason: "validation_passed" } }),
    ).toBe("运行收尾：成功 / 验收通过");
    expect(
      eventSummary({ type: "run_end", payload: { status: "budget_exhausted", stop_reason: "model_call_limit" } }),
    ).toBe("运行结束：预算耗尽 / 达到模型调用上限");
    expect(
      eventSummary({ type: "finalize", payload: { status: "cancelled", stop_reason: "cancelled" } }),
    ).toBe("运行收尾：已取消");
    expect(eventSummary({ type: "run_end", payload: { stop_reason: "lease_lost" } })).toBe(
      "运行结束：租约丢失",
    );
    expect(eventSummary({ type: "run_finished", payload: { status: "custom_state" } })).toBe(
      "运行结束：custom_state",
    );
    expect(eventSummary({ type: "model_response", payload: { node: "execute" } })).toBe(
      "模型响应（execute）",
    );
    expect(
      eventSummary({
        type: "model_response",
        payload: { node: "execute", tool_calls: [{}, {}] },
      }),
    ).toBe("模型响应（execute） · 2 个工具调用");
    expect(
      eventSummary({ type: "checkpoint", payload: { checkpoint: "abcdef1234567890" } }),
    ).toBe("工作区检查点 abcdef1234");
    expect(
      eventSummary({
        type: "run_end",
        payload: { status: "paused", stop_reason: "budget_topup:model_call_limit" },
      }),
    ).toBe("运行结束：已暂停 / 预算耗尽（达到模型调用上限）");
  });
});
