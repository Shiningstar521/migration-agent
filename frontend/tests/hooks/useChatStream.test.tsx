import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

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

function emptyPage() {
  return {
    messages: [],
    limit: 50,
    before_id: null,
    has_more: false,
  };
}

describe("useChatStream", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("ignores late callbacks from the previous task after switching taskId", async () => {
    vi.mocked(listChatMessages).mockImplementation(async (taskId: string) =>
      taskId === "t1" ? messagePage(1, "旧任务消息") : messagePage(2, "新任务消息"),
    );
    vi.mocked(postChatMessage).mockResolvedValue(new Response(null, { status: 200 }));
    let oldHandlers: Parameters<typeof consumeChatStream>[1] | null = null;
    let resolveOld: ((completed: boolean) => void) | null = null;
    vi.mocked(consumeChatStream).mockImplementation((_response, handlers) => {
      oldHandlers = handlers;
      return new Promise<boolean>((resolve) => {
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
      resolveOld?.(true);
      await Promise.resolve();
    });
    expect(result.current.error).toBeNull();
    expect(result.current.streaming).toBe(false);
    expect(result.current.messages.map((item) => item.content)).toEqual(["新任务消息"]);
  });

  it("refuses to send until initial history has loaded", async () => {
    let resolveHistory: ((page: ReturnType<typeof emptyPage>) => void) | null = null;
    vi.mocked(listChatMessages).mockReturnValue(
      new Promise((resolve) => {
        resolveHistory = resolve;
      }),
    );
    vi.mocked(postChatMessage).mockResolvedValue(new Response(null, { status: 200 }));
    vi.mocked(consumeChatStream).mockResolvedValue(true);
    const { result } = renderHook(() => useChatStream("t1"));
    expect(result.current.loading).toBe(true);

    expect(await result.current.send("你好")).toBe(false);
    expect(postChatMessage).not.toHaveBeenCalled();

    await act(async () => {
      resolveHistory?.(emptyPage());
    });
    await waitFor(() => expect(result.current.loading).toBe(false));
    let accepted = false;
    await act(async () => {
      accepted = await result.current.send("你好");
    });
    expect(accepted).toBe(true);
    expect(postChatMessage).toHaveBeenCalledWith("t1", "你好", expect.any(AbortSignal));
  });

  it("marks the reply aborted when the stream ends without done or error", async () => {
    vi.mocked(listChatMessages).mockResolvedValue(emptyPage());
    vi.mocked(postChatMessage).mockResolvedValue(new Response(null, { status: 200 }));
    vi.mocked(consumeChatStream).mockResolvedValue(false);
    const { result } = renderHook(() => useChatStream("t1"));
    await waitFor(() => expect(result.current.loading).toBe(false));

    await act(async () => {
      expect(await result.current.send("你好")).toBe(true);
    });

    await waitFor(() => expect(result.current.error).toContain("意外中断"));
    expect(result.current.streaming).toBe(false);
    const assistant = result.current.messages.find((item) => item.role === "assistant");
    expect(assistant?.aborted).toBe(true);
    expect(assistant?.streaming).toBeFalsy();
  });

  it("treats abort before response headers as a user stop", async () => {
    vi.mocked(listChatMessages).mockResolvedValue(emptyPage());
    vi.mocked(postChatMessage).mockImplementation(
      (_taskId, _content, signal) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener("abort", () => {
            const error = new Error("The operation was aborted.");
            error.name = "AbortError";
            reject(error);
          });
        }),
    );
    const { result } = renderHook(() => useChatStream("t1"));
    await waitFor(() => expect(result.current.loading).toBe(false));
    let pending!: Promise<boolean>;
    act(() => {
      pending = result.current.send("你好");
    });
    await waitFor(() => expect(postChatMessage).toHaveBeenCalled());

    act(() => {
      result.current.stop();
    });

    let accepted = false;
    await act(async () => {
      accepted = await pending;
    });
    expect(accepted).toBe(true);
    expect(result.current.error).toBeNull();
    expect(result.current.streaming).toBe(false);
    expect(result.current.messages.some((item) => item.role === "user")).toBe(true);
    const assistant = result.current.messages.find((item) => item.role === "assistant");
    expect(assistant?.aborted).toBe(true);
    expect(assistant?.streaming).toBe(false);
  });
});
