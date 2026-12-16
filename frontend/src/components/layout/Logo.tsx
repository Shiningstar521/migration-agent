import { Sparkles } from "lucide-react";

import { cn } from "../../lib/cn";

export function LogoMark({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
  const box = size === "lg" ? "h-14 w-14 rounded-2xl" : size === "sm" ? "h-7 w-7 rounded-lg" : "h-8 w-8 rounded-[10px]";
  const icon = size === "lg" ? 26 : size === "sm" ? 15 : 17;
  return (
    <span className={cn("inline-flex shrink-0 items-center justify-center bg-accent text-white", box)}>
      <Sparkles size={icon} strokeWidth={2.2} />
    </span>
  );
}

export function Logo({ size = "md", showName = true }: { size?: "sm" | "md" | "lg"; showName?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <LogoMark size={size} />
      {showName ? (
        <span
          className={cn(
            "hidden font-semibold tracking-tight text-ink sm:inline",
            size === "lg" ? "text-xl" : "text-[15px]",
          )}
        >
          Migration Agent
        </span>
      ) : null}
    </span>
  );
}
