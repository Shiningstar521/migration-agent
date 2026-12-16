import { FileSearch } from "lucide-react";

import { cn } from "../../lib/cn";
import { statusMeta } from "../../lib/format";
import { Button } from "../ui";

export function EventStatusBar({
  status,
  onOpenReview,
}: {
  status: string;
  onOpenReview: () => void;
}) {
  const meta = statusMeta(status);
  const scrollToFailure = () => {
    document.getElementById("failure-card")?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  return (
    <div className="shrink-0 border-t border-line bg-surface px-4 py-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className={cn("h-2 w-2 shrink-0 rounded-full", meta.dot)} />
          <span className={cn("truncate text-[13px] font-medium", meta.text)}>{meta.label}</span>
        </div>
        {status === "succeeded" ? (
          <Button variant="primary" size="sm" icon={<FileSearch size={14} />} onClick={onOpenReview}>
            查看结果审查
          </Button>
        ) : null}
        {status === "failed" ? (
          <Button variant="secondary" size="sm" onClick={scrollToFailure}>
            查看失败原因
          </Button>
        ) : null}
      </div>
      {status === "paused" ? (
        <p className="mt-1.5 text-[11.5px] leading-5 text-ink3">
          检查点已保存，点击对话区「继续任务」从原地恢复执行。
        </p>
      ) : null}
      {status === "interrupted" ? (
        <p className="mt-1.5 text-[11.5px] leading-5 text-ink3">
          运行已中断，点击「恢复任务」继续。
        </p>
      ) : null}
    </div>
  );
}
