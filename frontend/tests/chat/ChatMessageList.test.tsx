import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ChatMessage } from "../../src/api/types";
import { ChatMessageList } from "../../src/components/chat/ChatMessageList";

function message(id: string, content: string): ChatMessage {
  return { id, role: "assistant", content, createdAt: "2026-01-01T00:00:00Z" };
}

function configureScroller() {
  const scroller = document.querySelector(".overflow-y-auto") as HTMLDivElement;
  Object.defineProperty(scroller, "scrollHeight", { configurable: true, value: 1000 });
  Object.defineProperty(scroller, "clientHeight", { configurable: true, value: 300 });
  return scroller;
}

describe("ChatMessageList", () => {
  it("follows new messages only while the user is at the bottom", () => {
    const base = {
      loading: false,
      hasMore: false,
      loadingEarlier: false,
      onLoadEarlier: vi.fn(),
    };
    const { rerender } = render(
      <ChatMessageList {...base} messages={[message("m1", "第一条")]}>
        <div data-testid="run-card">卡片</div>
      </ChatMessageList>,
    );
    const scroller = configureScroller();
    scroller.scrollTop = 700;
    fireEvent.scroll(scroller);

    rerender(
      <ChatMessageList {...base} messages={[message("m1", "第一条"), message("m2", "第二条")]}>
        <div data-testid="run-card">卡片</div>
      </ChatMessageList>,
    );
    expect(scroller.scrollTop).toBe(1000);

    // User scrolls up to read history; new content must not pull them down.
    scroller.scrollTop = 100;
    fireEvent.scroll(scroller);
    rerender(
      <ChatMessageList
        {...base}
        messages={[message("m1", "第一条"), message("m2", "第二条"), message("m3", "第三条")]}
      >
        <div data-testid="run-card">卡片更新</div>
      </ChatMessageList>,
    );
    expect(scroller.scrollTop).toBe(100);

    // Returning to the bottom re-enables following.
    scroller.scrollTop = 700;
    fireEvent.scroll(scroller);
    rerender(
      <ChatMessageList
        {...base}
        messages={[
          message("m1", "第一条"),
          message("m2", "第二条"),
          message("m3", "第三条"),
          message("m4", "第四条"),
        ]}
      >
        <div data-testid="run-card">卡片更新</div>
      </ChatMessageList>,
    );
    expect(scroller.scrollTop).toBe(1000);
  });

  it("resets follow mode and scrolls to bottom when switching conversations", () => {
    const base = {
      loading: false,
      hasMore: false,
      loadingEarlier: false,
      onLoadEarlier: vi.fn(),
    };
    const { rerender } = render(
      <ChatMessageList {...base} conversationKey="t1" messages={[message("m1", "旧消息")]}>
        <div />
      </ChatMessageList>,
    );
    const scroller = configureScroller();
    scroller.scrollTop = 100;
    fireEvent.scroll(scroller);
    rerender(
      <ChatMessageList {...base} conversationKey="t2" messages={[message("m2", "新消息")]}>
        <div />
      </ChatMessageList>,
    );
    expect(scroller.scrollTop).toBe(1000);
  });

  it("preserves viewport position when loading earlier messages", () => {
    const onLoadEarlier = vi.fn();
    const base = {
      loading: false,
      hasMore: true,
      onLoadEarlier,
    };
    const { rerender } = render(
      <ChatMessageList
        {...base}
        loadingEarlier={false}
        messages={[message("m1", "第一条"), message("m2", "第二条")]}
      >
        <div />
      </ChatMessageList>,
    );
    const scroller = configureScroller();
    scroller.scrollTop = 0;
    fireEvent.click(screen.getByRole("button", { name: "加载更早消息" }));
    expect(onLoadEarlier).toHaveBeenCalledTimes(1);
    rerender(
      <ChatMessageList
        {...base}
        loadingEarlier
        messages={[message("m1", "第一条"), message("m2", "第二条")]}
      >
        <div />
      </ChatMessageList>,
    );
    Object.defineProperty(scroller, "scrollHeight", { configurable: true, value: 1300 });
    rerender(
      <ChatMessageList
        {...base}
        loadingEarlier={false}
        messages={[message("m0", "更早"), message("m1", "第一条"), message("m2", "第二条")]}
      >
        <div />
      </ChatMessageList>,
    );
    expect(scroller.scrollTop).toBe(300);
  });

  it("only rerenders children without forcing a scroll", () => {
    const base = {
      messages: [message("m1", "第一条")],
      loading: false,
      hasMore: false,
      loadingEarlier: false,
      onLoadEarlier: vi.fn(),
    };
    const { rerender } = render(
      <ChatMessageList {...base}>
        <div>旧卡片</div>
      </ChatMessageList>,
    );
    const scroller = configureScroller();
    scroller.scrollTop = 100;
    fireEvent.scroll(scroller);
    rerender(
      <ChatMessageList {...base}>
        <div>新卡片</div>
      </ChatMessageList>,
    );
    expect(scroller.scrollTop).toBe(100);
    expect(screen.getByText("新卡片")).toBeInTheDocument();
  });
});
