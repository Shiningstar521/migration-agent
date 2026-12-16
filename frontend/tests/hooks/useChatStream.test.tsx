import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { consumeChatStream } from "../../src/api/chatStream";
import { listChatMessages, postChatMessage } from "../../src/api/endpoints";
import { useChatStream } from "../../src/hooks/useChatStream";

vi.mock("../../src/api/endpoints", () => ({
  listChatMessages: vi.fn(),
  postChatMessage: vi.fn(),
}));

vi.mock("../../src/api/chatStream", () => ({
  consumeChatStream: vi.fn(),
}));

function messagePage(id: number, content: string) {
  return {
    messages: [
      {
        id,
        task_id: "t",
        role: "assistant" as const,
        content,
        metadata: {},
        created_at: "2026-01-01T00:00:00Z",
      },
    ],
    limit: 50,
    before_id: null,
    has_more: false,
  };
}

describe("useChatStream", () => {
  it("ignores late callbacks from the previous task after switching taskId", async () => {
    vi.mocked(listChatMessages).mockImplementation(async (taskId: string) =>
      taskId === "t1" ? messagePage(1, "旧任务消息") : messagePage(2, "新任务消息"),
    );
    vi.mocked(postChatMessage).mockResolvedValue(new Response(null, { status: 200 }));
    let oldHandlers: Parameters<typeof consumeChatStream>[1] | null = null;
    let resolveOld: (() => void) | null = null;
    vi.mocked(consumeChatStream).mockImplementation((_response, handlers) => {
      oldHandlers = handlers;
      return new Promise<void>((resolve) => {
        resolveOld = resolve;
      });
    });

    const { result, rerender } = renderHook(({ taskId }) => useChatStream(taskId), {
      initialProps: { taskId: "t1" },
    });
    await waitFor(() =>
      expect(result.current.messages.map((item) => item.content)).toEqual(["旧任务消息"]),
    );
    await act(async () => {
      expect(await result.current.send("你好")).toBe(true);
    });
    expect(result.current.streaming).toBe(true);

    rerender({ taskId: "t2" });
    await waitFor(() =>
      expect(result.current.messages.map((item) => item.content)).toEqual(["新任务消息"]),
    );
    expect(result.current.streaming).toBe(false);

    await act(async () => {
      oldHandlers?.onError?.({ code: "chat_error", message: "旧任务失败" });
      oldHandlers?.onDelta?.("旧任务残余");
      resolveOld?.();
      await Promise.resolve();
    });
    expect(result.current.error).toBeNull();
    expect(result.current.streaming).toBe(false);
    expect(result.current.messages.map((item) => item.content)).toEqual(["新任务消息"]);
  });
});
