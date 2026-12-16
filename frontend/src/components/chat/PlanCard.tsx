import { AlertTriangle, FileCode2, FileSearch, ShieldCheck } from "lucide-react";

import type { Plan } from "../../api/types";
import { Badge, Button } from "../ui";

export function PlanCard({
  plan,
  onApprove,
  onReject,
  busy = false,
}: {
  plan: Plan;
  onApprove: () => void;
  onReject: () => void;
  busy?: boolean;
}) {
  return (
    <div className="animate-fade-up rounded-2xl border border-line bg-surface p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent-soft text-accent">
            <FileSearch size={16} />
          </span>
          <div>
            <h3 className="text-[15px] font-semibold text-ink">迁移计划</h3>
            <p className="text-xs text-ink3">人工确认点 · 批准后才会修改代码</p>
          </div>
        </div>
        <Badge tone="warning">等待人工确认</Badge>
      </div>

      <p className="mt-4 text-[13.5px] leading-6 text-ink2">{plan.summary}</p>

      <ol className="mt-4 space-y-2.5">
        {plan.steps.map((step, index) => (
          <li key={`${index}-${step.title}`} className="flex gap-3">
            <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accent-soft text-[11px] font-semibold text-accent">
              {index + 1}
            </span>
            <div className="min-w-0">
              <p className="text-[13px] font-medium text-ink">{step.title}</p>
              {step.detail ? (
                <p className="mt-0.5 text-[12.5px] leading-5 text-ink2">{step.detail}</p>
              ) : null}
            </div>
          </li>
        ))}
      </ol>

      {plan.files.length > 0 ? (
        <div className="mt-4 flex flex-wrap gap-1.5">
          {plan.files.map((file) => (
            <span
              key={file}
              className="inline-flex items-center gap-1 rounded-lg bg-muted px-2 py-1 font-mono text-[11.5px] text-ink2"
            >
              <FileCode2 size={12} className="text-ink3" />
              {file}
            </span>
          ))}
        </div>
      ) : null}

      <div className="mt-4 space-y-1.5 rounded-xl bg-muted/50 p-3 text-[12.5px] leading-5 text-ink2">
        <p className="flex gap-2">
          <ShieldCheck size={15} className="mt-0.5 shrink-0 text-success" />
          <span>
            <span className="font-medium text-ink">验收方式：</span>
            {plan.validation}
          </span>
        </p>
        {plan.risks.map((risk) => (
          <p key={risk} className="flex gap-2">
            <AlertTriangle size={15} className="mt-0.5 shrink-0 text-warning" />
            <span>
              <span className="font-medium text-ink">风险提示：</span>
              {risk}
            </span>
          </p>
        ))}
      </div>

      <div className="mt-5 flex items-center justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" size="sm" disabled={busy} onClick={onReject}>
          拒绝计划
        </Button>
        <Button variant="primary" size="sm" disabled={busy} onClick={onApprove}>
          批准并执行
        </Button>
      </div>
    </div>
  );
}
