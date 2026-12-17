import { useCallback, useEffect, useRef, useState } from "react";

import { consumeChatStream } from "../api/chatStream";
import { listChatMessages, postChatMessage } from "../api/endpoints";
import type { ChatMessage, ChatMessageModel } from "../api/types";
import { errorMessage } from "../lib/api";

const PAGE_SIZE = 50;
const MAX_CHAT_CHARS = 4_000;

function toViewMessage(model: ChatMessageModel): ChatMessage {
  return {
    id: `server-${model.id}`,
    serverId: model.id,
    role: model.role,
    content: model.content,
    createdAt: model.created_at ?? new Date().toISOString(),
    aborted: model.metadata?.aborted === true,
  };
}

function errorText(code?: string, message?: string): string {
  if (code === "chat_timeout") {
    return "对话响应超时，请稍后重试";
  }
  if (code === "chat_error") {
    return "对话模型请求失败，请稍后重试";
  }
  return message ?? "对话请求失败";
}

export function useChatStream(taskId: string) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const sessionRef = useRef(0);
  const counterRef = useRef(0);

  useEffect(() => {
    const session = sessionRef.current + 1;
    sessionRef.current = session;
    setMessages([]);
    setHasMore(false);
    setLoadingEarlier(false);
    setError(null);
    setStreaming(false);
    setLoading(true);
    listChatMessages(taskId, undefined, PAGE_SIZE)
      .then((response) => {
        if (sessionRef.current !== session) {
          return;
        }
        setMessages(response.messages.map(toViewMessage));
        setHasMore(response.has_more);
      })
      .catch((caught) => {
        if (sessionRef.current === session) {
          setError(errorMessage(caught, "加载对话记录失败"));
        }
      })
      .finally(() => {
        if (sessionRef.current === session) {
          setLoading(false);
        }
      });
    return () => {
      if (sessionRef.current === session) {
        sessionRef.current += 1;
      }
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, [taskId]);

  const loadEarlier = useCallback(async () => {
    if (loadingEarlier || !hasMore) {
      return;
    }
    const ids = messages.map((item) => item.serverId).filter((id): id is number => Boolean(id));
    if (ids.length === 0) {
      setHasMore(false);
      return;
    }
    const session = sessionRef.current;
    setLoadingEarlier(true);
    try {
      const response = await listChatMessages(taskId, Math.min(...ids), PAGE_SIZE);
      if (sessionRef.current !== session) {
        return;
      }
      const earlier = response.messages.map(toViewMessage);
      setMessages((prev) => {
        const seen = new Set(prev.map((item) => item.serverId).filter(Boolean));
        const fresh = earlier.filter((item) => !seen.has(item.serverId));
        return [...fresh, ...prev];
      });
      setHasMore(response.has_more);
    } catch (caught) {
      if (sessionRef.current === session) {
        setError(errorMessage(caught, "加载更早对话失败"));
      }
    } finally {
      if (sessionRef.current === session) {
        setLoadingEarlier(false);
      }
    }
  }, [hasMore, loadingEarlier, messages, taskId]);

  const send = useCallback(
    async (content: string): Promise<boolean> => {
      const trimmed = content.trim();
      if (!trimmed || trimmed.length > MAX_CHAT_CHARS || loading || abortRef.current) {
        return false;
      }
      const session = sessionRef.current;
      setError(null);
      counterRef.current += 1;
      const stamp = counterRef.current;
      const tempUserId = `local-user-${stamp}`;
      const tempAssistantId = `local-assistant-${stamp}`;
      const now = new Date().toISOString();
      const controller = new AbortController();
      abortRef.current = controller;
      setStreaming(true);
      setMessages((prev) => [
        ...prev,
        { id: tempUserId, role: "user", content: trimmed, createdAt: now },
        { id: tempAssistantId, role: "assistant", content: "", createdAt: now, streaming: true },
      ]);

      let response: Response;
      try {
        response = await postChatMessage(taskId, trimmed, controller.signal);
      } catch (caught) {
        if (abortRef.current === controller) {
          abortRef.current = null;
        }
        if (sessionRef.current !== session) {
          return false;
        }
        const aborted =
          controller.signal.aborted ||
          (caught instanceof Error && caught.name === "AbortError");
        if (aborted) {
          setStreaming(false);
          setMessages((prev) =>
            prev.map((item) =>
              item.id === tempAssistantId
                ? { ...item, streaming: false, aborted: true }
                : item,
            ),
          );
          return true;
        }
        setStreaming(false);
        setMessages((prev) =>
          prev.filter((item) => item.id !== tempUserId && item.id !== tempAssistantId),
        );
        const message = errorMessage(caught, "发送消息失败");
        const code = (caught as { code?: string }).code;
        setError(
          code === "chat_unavailable"
            ? "模型未配置，请先完成模型设置"
            : code === "chat_busy"
              ? "上一条消息仍在生成，请稍候"
              : message,
        );
        return false;
      }

      void consumeChatStream(response, {
        onUserMessage: (payload) => {
          if (sessionRef.current !== session) {
            return;
          }
          const serverId = typeof payload.id === "number" ? payload.id : undefined;
          const serverContent = typeof payload.content === "string" ? payload.content : trimmed;
          const createdAt =
            typeof payload.created_at === "string" ? payload.created_at : now;
          setMessages((prev) =>
            prev.map((item) =>
              item.id === tempUserId
                ? {
                    id: serverId ? `server-${serverId}` : tempUserId,
                    serverId,
                    role: "user",
                    content: serverContent,
                    createdAt,
                  }
                : item,
            ),
          );
        },
        onDelta: (text) => {
          if (sessionRef.current !== session || !text) {
            return;
          }
          setMessages((prev) =>
            prev.map((item) =>
              item.id === tempAssistantId ? { ...item, content: item.content + text } : item,
            ),
          );
        },
        onDone: (payload) => {
          if (sessionRef.current !== session) {
            return;
          }
          const raw = payload.message;
          if (raw && typeof raw === "object" && !Array.isArray(raw)) {
            const done = toViewMessage(raw as ChatMessageModel);
            setMessages((prev) =>
              prev.map((item) => (item.id === tempAssistantId ? done : item)),
            );
          } else {
            setMessages((prev) =>
              prev.map((item) =>
                item.id === tempAssistantId ? { ...item, streaming: false } : item,
              ),
            );
          }
        },
        onError: (payload) => {
          if (sessionRef.current !== session) {
            return;
          }
          setError(errorText(payload.code, payload.message));
          setMessages((prev) =>
            prev.map((item) =>
              item.id === tempAssistantId
                ? { ...item, streaming: false, aborted: true }
                : item,
            ),
          );
        },
      })
        .then((completed) => {
          if (completed || sessionRef.current !== session) {
            return;
          }
          setError("对话连接意外中断，回复可能不完整");
          setMessages((prev) =>
            prev.map((item) =>
              item.id === tempAssistantId ? { ...item, streaming: false, aborted: true } : item,
            ),
          );
        })
        .catch((caught) => {
          if (sessionRef.current !== session) {
            return;
          }
          if ((caught as { name?: string })?.name === "AbortError" || controller.signal.aborted) {
            setMessages((prev) =>
              prev.map((item) =>
                item.id === tempAssistantId
                  ? { ...item, streaming: false, aborted: true }
                  : item,
              ),
            );
            return;
          }
          setError(errorMessage(caught, "对话流中断"));
          setMessages((prev) =>
            prev.map((item) =>
              item.id === tempAssistantId ? { ...item, streaming: false, aborted: true } : item,
            ),
          );
        })
        .finally(() => {
          if (abortRef.current === controller) {
            abortRef.current = null;
          }
          if (sessionRef.current === session) {
            setStreaming(false);
            setMessages((prev) =>
              prev.map((item) =>
                item.id === tempAssistantId && item.streaming
                  ? { ...item, streaming: false }
                  : item,
              ),
            );
          }
        });
      return true;
    },
    [loading, taskId],
  );

  const stop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  return {
    messages,
    hasMore,
    loading,
    loadingEarlier,
    streaming,
    error,
    send,
    stop,
    loadEarlier,
  };
}
