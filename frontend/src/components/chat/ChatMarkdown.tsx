import type { ReactNode } from "react";

function renderInline(text: string): ReactNode[] {
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, index) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={index} className="rounded bg-muted px-1 py-0.5 font-mono text-[12.5px] text-ink">
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={index}>{part}</span>;
  });
}

/** Lightweight Markdown: paragraphs, fenced code blocks and inline code. */
export function ChatMarkdown({ content }: { content: string }) {
  const blocks = content.split(/```/);
  return (
    <div className="space-y-2.5">
      {blocks.map((block, blockIndex) => {
        if (blockIndex % 2 === 1) {
          const newline = block.indexOf("\n");
          const language = newline === -1 ? block.trim() : block.slice(0, newline).trim();
          const code = newline === -1 ? "" : block.slice(newline + 1);
          return (
            <pre
              key={blockIndex}
              className="overflow-x-auto rounded-xl border border-line bg-muted/60 p-3 font-mono text-[12px] leading-5 text-ink"
              data-language={language || undefined}
            >
              <code>{code.replace(/\n$/, "")}</code>
            </pre>
          );
        }
        return block
          .split(/\n{2,}/)
          .map((paragraph) => paragraph.trim())
          .filter(Boolean)
          .map((paragraph, paragraphIndex) => (
            <p
              key={`${blockIndex}-${paragraphIndex}`}
              className="whitespace-pre-wrap text-[14px] leading-7 text-ink"
            >
              {renderInline(paragraph)}
            </p>
          ));
      })}
    </div>
  );
}
