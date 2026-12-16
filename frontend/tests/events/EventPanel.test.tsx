import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { EventPanel } from "../../src/components/events/EventPanel";
import type { TaskEvent } from "../../src/api/types";

function event(id: number, type: string, summary: string): TaskEvent {
  return { id, type, at: "2026-01-01T10:00:00Z", summary, payload: { seq: id } };
}

describe("EventPanel", () => {
  it("shows paused status text and pause event labels", () => {
    render(
      <EventPanel
        status="paused"
        events={[
          event(1, "run_paused", "等待人工确认迁移计划"),
          event(2, "run_pause_requested", "用户请求暂停任务"),
          event(3, "run_paused_by_user", "任务已暂停，检查点已保存"),
          event(4, "custom_event", ""),
        ]}
        onOpenReview={() => undefined}
      />,
    );
    expect(screen.getAllByText("任务暂停中").length).toBeGreaterThan(0);
    expect(screen.getByText("检查点已保存，点击对话区「继续任务」从原地恢复执行。")).toBeInTheDocument();
    expect(screen.getByText("等待人工确认")).toBeInTheDocument();
    expect(screen.getByText("请求暂停")).toBeInTheDocument();
    expect(screen.getAllByText("任务已暂停").length).toBeGreaterThan(0);
    expect(screen.getByText("custom_event")).toBeInTheDocument();
    expect(screen.getAllByTestId("event-item")).toHaveLength(4);
  });

  it("shows interrupted status hint", () => {
    render(
      <EventPanel
        status="interrupted"
        events={[event(1, "lease_expired", "执行租约过期")]}
        onOpenReview={() => undefined}
      />,
    );
    expect(screen.getByText("运行已中断，点击「恢复任务」继续。")).toBeInTheDocument();
  });

  it("pauses auto-scroll when the user scrolls up and offers 回到底部", () => {
    render(
      <EventPanel
        status="running"
        events={[event(1, "run_start", "开始"), event(2, "model_called", "模型调用")]}
        onOpenReview={() => undefined}
      />,
    );
    const timeline = screen.getByTestId("event-timeline");
    Object.defineProperty(timeline, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(timeline, "clientHeight", { configurable: true, value: 300 });
    timeline.scrollTop = 100;
    fireEvent.scroll(timeline);

    const back = screen.getByRole("button", { name: /回到底部/ });
    fireEvent.click(back);
    expect(screen.queryByRole("button", { name: /回到底部/ })).not.toBeInTheDocument();
  });

  it("ignores scroll events during programmatic smooth scrolling until scrollend", () => {
    const initial = [event(1, "run_start", "开始")];
    const { rerender } = render(
      <EventPanel status="running" events={initial} onOpenReview={() => undefined} />,
    );
    const timeline = screen.getByTestId("event-timeline");
    Object.defineProperty(timeline, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(timeline, "clientHeight", { configurable: true, value: 300 });
    rerender(
      <EventPanel
        status="running"
        events={[...initial, event(2, "model_called", "模型调用")]}
        onOpenReview={() => undefined}
      />,
    );
    timeline.scrollTop = 0;
    fireEvent.scroll(timeline);
    expect(screen.queryByRole("button", { name: /回到底部/ })).not.toBeInTheDocument();
    timeline.dispatchEvent(new Event("scrollend"));
    fireEvent.scroll(timeline);
    expect(screen.getByRole("button", { name: /回到底部/ })).toBeInTheDocument();
  });

  it("offers review from the status bar on success and collapses persistently", () => {
    const onOpenReview = vi.fn();
    window.localStorage.clear();
    render(
      <EventPanel
        status="succeeded"
        events={[event(1, "run_finished", "运行结束")]}
        onOpenReview={onOpenReview}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /查看结果审查/ }));
    expect(onOpenReview).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "折叠执行事件" }));
    expect(screen.getByRole("button", { name: "展开执行事件" })).toBeInTheDocument();
    expect(window.localStorage.getItem("ma.events")).toBe("true");
  });
});
