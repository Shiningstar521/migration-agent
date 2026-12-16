import type { ReactNode } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info } from "lucide-react";

import { cn } from "../../lib/cn";

export type AlertTone = "info" | "danger" | "warning" | "success";

const ALERT_CLASS: Record<AlertTone, string> = {
  info: "bg-info-soft/70 text-info border-info/20",
  danger: "bg-danger-soft text-danger border-danger/25",
  warning: "bg-warning-soft/80 text-warning border-warning/25",
  success: "bg-success-soft text-success border-success/20",
};

const ALERT_ICON: Record<AlertTone, ReactNode> = {
  info: <Info size={16} className="mt-0.5 shrink-0" />,
  danger: <AlertCircle size={16} className="mt-0.5 shrink-0" />,
  warning: <AlertTriangle size={16} className="mt-0.5 shrink-0" />,
  success: <CheckCircle2 size={16} className="mt-0.5 shrink-0" />,
};

export function Alert({
  tone = "info",
  children,
  className,
  action,
}: {
  tone?: AlertTone;
  children: ReactNode;
  className?: string;
  action?: ReactNode;
}) {
  return (
    <div
      className={cn(
        "flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-[13px] leading-5",
        ALERT_CLASS[tone],
        className,
      )}
      role="alert"
    >
      {ALERT_ICON[tone]}
      <div className="min-w-0 flex-1">{children}</div>
      {action}
    </div>
  );
}
