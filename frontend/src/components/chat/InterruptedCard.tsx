import { WifiOff } from "lucide-react";

export function InterruptedCard() {
  return (
    <div className="animate-fade-up rounded-2xl border border-warning/30 bg-warning-soft/45 p-5">
      <div className="flex items-start gap-2.5">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-surface text-warning">
          <WifiOff size={16} />
        </span>
        <div className="min-w-0">
          <h3 className="text-[15px] font-semibold text-ink">运行已中断</h3>
          <p className="mt-1 text-[13px] leading-6 text-ink2">
            执行租约过期或 worker 进程中断后被对账标记为 interrupted，已完成的工作与检查点仍然保留。
            点击输入区「恢复任务」，后端会先做 preflight 检查，再决定从检查点继续或重新开始。
          </p>
        </div>
      </div>
    </div>
  );
}
