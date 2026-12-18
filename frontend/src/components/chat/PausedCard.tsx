import { Pause, Play } from "lucide-react";

import { Button } from "../ui";

export function PausedCard({
  onResume,
  busy = false,
  modelUnavailable = false,
}: {
  onResume: () => void;
  busy?: boolean;
  modelUnavailable?: boolean;
}) {
  return (
    <div className="animate-fade-up rounded-2xl border border-warning/30 bg-warning-soft/45 p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-surface text-warning">
            <Pause size={16} />
          </span>
          <div>
            <h3 className="text-[15px] font-semibold text-ink">
              {modelUnavailable ? "模型连接中断" : "任务已暂停"}
            </h3>
            <p className="mt-0.5 text-xs text-ink3">
              {modelUnavailable
                ? "检查点已保存，模型服务恢复后可继续任务"
                : "检查点已保存，暂停期间不计入时间预算"}
            </p>
          </div>
        </div>
        <Button variant="primary" size="sm" icon={<Play size={14} />} disabled={busy} onClick={onResume}>
          继续任务
        </Button>
      </div>
    </div>
  );
}
