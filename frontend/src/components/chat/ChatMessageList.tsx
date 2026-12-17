import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";

import type { ChatMessage as ChatMessageView } from "../../api/types";
import { Spinner } from "../ui";
import { ChatMessage } from "./ChatMessage";

const BOTTOM_THRESHOLD = 40;

interface PendingPrepend {
  count: number;
  scrollHeight: number;
  scrollTop: number;
}

export function ChatMessageList({
  conversationKey,
  description,
  messages,
  loading,
  hasMore,
  loadingEarlier,
  onLoadEarlier,
  children,
}: {
  conversationKey?: string;
  description?: string | null;
  messages: ChatMessageView[];
  loading: boolean;
  hasMore: boolean;
  loadingEarlier: boolean;
  onLoadEarlier: () => void;
  children?: ReactNode;
}) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const followRef = useRef(true);
  const pendingPrependRef = useRef<PendingPrepend | null>(null);
  const suppressAutoFollowRef = useRef(false);
  const lastContent = messages.length > 0 ? messages[messages.length - 1].content : "";

  useEffect(() => {
    followRef.current = true;
    pendingPrependRef.current = null;
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [conversationKey]);

  useEffect(() => {
    if (suppressAutoFollowRef.current) {
      suppressAutoFollowRef.current = false;
      return;
    }
    if (!followRef.current || pendingPrependRef.current) {
      return;
    }
    const el = scrollRef.current;
    if (el) {
      // Immediate jump avoids intermediate scroll events disabling follow mode.
      el.scrollTop = el.scrollHeight;
    }
  }, [messages.length, lastContent]);

  useLayoutEffect(() => {
    const pending = pendingPrependRef.current;
    if (!pending) {
      return;
    }
    if (messages.length !== pending.count) {
      const el = scrollRef.current;
      if (el) {
        el.scrollTop = pending.scrollTop + (el.scrollHeight - pending.scrollHeight);
      }
      pendingPrependRef.current = null;
      suppressAutoFollowRef.current = true;
    } else if (!loadingEarlier) {
      pendingPrependRef.current = null;
    }
  }, [hasMore, loadingEarlier, messages.length]);

  const requestEarlier = () => {
    const el = scrollRef.current;
    if (!el || !hasMore || loadingEarlier) {
      return;
    }
    pendingPrependRef.current = {
      count: messages.length,
      scrollHeight: el.scrollHeight,
      scrollTop: el.scrollTop,
    };
    onLoadEarlier();
  };

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) {
      return;
    }
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_THRESHOLD;
    followRef.current = atBottom;
    if (el.scrollTop <= 8 && hasMore && !loadingEarlier) {
      requestEarlier();
    }
  };

  return (
    <div ref={scrollRef} onScroll={handleScroll} className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-[760px] space-y-5 px-4 py-6 sm:px-6">
        {hasMore ? (
          <div className="flex justify-center">
            <button
              type="button"
              onClick={requestEarlier}
              disabled={loadingEarlier}
              className="rounded-lg px-3 py-1 text-[12px] font-medium text-ink3 transition-colors hover:bg-muted hover:text-ink disabled:opacity-50"
            >
              {loadingEarlier ? "加载中…" : "加载更早消息"}
            </button>
          </div>
        ) : null}
        {loading && messages.length === 0 ? (
          <div className="flex items-center justify-center gap-2 py-4 text-xs text-ink3">
            <Spinner size={14} /> 加载对话记录…
          </div>
        ) : null}

        {description ? (
          <div className="flex justify-end">
            <div className="max-w-[82%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-muted px-4 py-2.5 text-[14px] leading-6 text-ink">
              {description}
            </div>
          </div>
        ) : null}

        {messages.map((message) => (
          <ChatMessage key={message.id} message={message} />
        ))}

        {children}
        <div id="chat-end" />
      </div>
    </div>
  );
}
