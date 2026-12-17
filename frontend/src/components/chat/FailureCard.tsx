import { XCircle } from "lucide-react";

import type { Run } from "../../api/types";
import { statusLabel } from "../../lib/eventLabels";
import { Button } from "../ui";

export function FailureCard({ run, onNewTask }: { run: Run; onNewTask: () => void }) {
  return (
    <div
      id="failure-card"
      className="animate-fade-up rounded-2xl border border-danger/30 bg-danger-soft/40 p-5"
    >
      <div className="flex items-start gap-2.5">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-surface text-danger">
          <XCircle size={17} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-[15px] font-semibold text-ink">任务执行失败</h3>
          <p className="mt-1 text-[13px] leading-6 text-ink2">{run.errorMessage ?? "任务未能完成。"}</p>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
            {run.errorCode ? (
              <span
                className="rounded bg-surface px-1.5 py-0.5 font-mono text-danger"
                title={run.errorCode}
              >
                错误码 {statusLabel(run.errorCode)}
              </span>
            ) : null}
            {run.stopReason ? (
              <span
                className="rounded bg-surface px-1.5 py-0.5 font-mono text-ink2"
                title={run.stopReason}
              >
                停止原因 {statusLabel(run.stopReason)}
              </span>
            ) : null}
          </div>
        </div>
      </div>
      <div className="mt-4 flex justify-end border-t border-line pt-4">
        <Button variant="secondary" size="sm" onClick={onNewTask}>
          新建任务（预填配置）
        </Button>
      </div>
    </div>
  );
}
