import type { ChatMessage as ChatMessageView } from "../../api/types";
import { cn } from "../../lib/cn";
import { LogoMark } from "../layout/Logo";
import { ChatMarkdown } from "./ChatMarkdown";

export function ChatMessage({ message }: { message: ChatMessageView }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[82%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-muted px-4 py-2.5 text-[14px] leading-6 text-ink">
          {message.content}
        </div>
      </div>
    );
  }
  return (
    <div className="flex gap-3">
      <LogoMark size="sm" />
      <div className="min-w-0 flex-1 pt-0.5">
        {message.content ? (
          <div className={cn(message.streaming && "streaming-caret")}>
            <ChatMarkdown content={message.content} />
          </div>
        ) : (
          <p className={cn("text-[14px] leading-7 text-ink3", message.streaming && "streaming-caret")}>
            {message.streaming ? "正在思考…" : ""}
          </p>
        )}
        {message.aborted ? (
          <p className="mt-1 text-[11.5px] text-ink3">生成已中止，内容已保留。</p>
        ) : null}
      </div>
    </div>
  );
}
