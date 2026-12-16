import type { ReactNode } from "react";

import { cn } from "../../lib/cn";
import { statusMeta } from "../../lib/format";

type BadgeTone = "neutral" | "info" | "success" | "warning" | "danger" | "accent";

const BADGE_CLASS: Record<BadgeTone, string> = {
  neutral: "bg-muted text-ink2",
  info: "bg-info-soft text-info",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
  accent: "bg-accent-soft text-accent",
};

export function Badge({
  tone = "neutral",
  children,
  className,
}: {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium leading-4",
        BADGE_CLASS[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

/** Status badge derived from the shared STATUS_META table. */
export function StatusTag({ status, className }: { status: string; className?: string }) {
  const meta = statusMeta(status);
  return (
    <Badge tone={meta.badge} className={className}>
      <span className={cn("h-1.5 w-1.5 rounded-full", meta.dot)} />
      {meta.label}
    </Badge>
  );
}
