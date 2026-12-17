import { parseSseBuffer, type SseFrame } from "./events";

export interface ChatStreamHandlers {
  onUserMessage?: (payload: Record<string, unknown>) => void;
  onDelta?: (text: string) => void;
  onDone?: (payload: Record<string, unknown>) => void;
  onError?: (payload: { code?: string; message?: string }) => void;
}

/** Read a chat POST SSE response until done/error or abort. Returns whether a terminal frame arrived. */
export async function consumeChatStream(
  response: Response,
  handlers: ChatStreamHandlers,
): Promise<boolean> {
  if (!response.body) {
    return false;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let completed = false;
  const dispatch = (frame: SseFrame) => {
    let payload: Record<string, unknown> = {};
    try {
      const parsed = JSON.parse(frame.data);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        payload = parsed as Record<string, unknown>;
      }
    } catch {
      return;
    }
    if (frame.event === "user_message") {
      handlers.onUserMessage?.(payload);
    } else if (frame.event === "delta") {
      handlers.onDelta?.(typeof payload.text === "string" ? payload.text : "");
    } else if (frame.event === "done") {
      completed = true;
      handlers.onDone?.(payload);
    } else if (frame.event === "error") {
      completed = true;
      handlers.onError?.({
        code: typeof payload.code === "string" ? payload.code : undefined,
        message: typeof payload.message === "string" ? payload.message : undefined,
      });
    }
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const parsed = parseSseBuffer(buffer);
      buffer = parsed.rest;
      for (const frame of parsed.frames) {
        dispatch(frame);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) {
      for (const frame of parseSseBuffer(`${buffer}\n\n`).frames) {
        dispatch(frame);
      }
    }
    return completed;
  } finally {
    reader.releaseLock();
  }
}
