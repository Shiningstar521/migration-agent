import type { ReactNode } from "react";

import { useInView } from "../../hooks/useInView";
import { cn } from "../../lib/cn";

const DELAY_CLASS = ["", "delay-100", "delay-200", "delay-300"] as const;

/** Fades, blurs and lifts content into view once as it scrolls into the viewport. */
export function Reveal({
  children,
  delay = 0,
  className,
}: {
  children: ReactNode;
  delay?: 0 | 1 | 2 | 3;
  className?: string;
}) {
  const { ref, inView } = useInView<HTMLDivElement>();
  return (
    <div
      ref={ref}
      className={cn(
        "motion-safe:transition-all motion-safe:duration-700 motion-safe:ease-out",
        DELAY_CLASS[delay],
        inView
          ? "translate-y-0 opacity-100 blur-0"
          : "translate-y-8 opacity-0 blur-sm",
        className,
      )}
    >
      {children}
    </div>
  );
}
