import { Check, Monitor, Moon, Sun } from "lucide-react";

import { cn } from "../../lib/cn";
import type { ThemePreference } from "../../lib/theme";
import { useTheme } from "../../providers/ThemeProvider";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../ui";

const OPTIONS: { value: ThemePreference; label: string; icon: typeof Monitor }[] = [
  { value: "system", label: "跟随系统", icon: Monitor },
  { value: "light", label: "浅色", icon: Sun },
  { value: "dark", label: "深色", icon: Moon },
];

function TriggerIcon({ preference }: { preference: ThemePreference }) {
  if (preference === "light") {
    return <Sun size={16} />;
  }
  if (preference === "dark") {
    return <Moon size={16} />;
  }
  return <Monitor size={16} />;
}

/** Appearance switcher: round icon button on Landing, full row in the sidebar. */
export function ThemeMenu({
  variant = "icon",
  collapsed = false,
}: {
  variant?: "icon" | "row";
  collapsed?: boolean;
}) {
  const { preference, setPreference } = useTheme();
  const dense = variant === "row" && collapsed;

  const menu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        {variant === "icon" ? (
          <button
            type="button"
            aria-label="外观主题"
            title="外观主题"
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-surface text-ink2 transition-colors hover:border-line2 hover:text-ink"
          >
            <TriggerIcon preference={preference} />
          </button>
        ) : (
          <button
            type="button"
            aria-label="外观主题"
            title={dense ? "外观主题" : undefined}
            className={cn(
              "flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-muted/70",
              dense && "justify-center px-0",
            )}
          >
            <TriggerIcon preference={preference} />
            {dense ? null : (
              <span className="min-w-0 flex-1">
                <span className="block text-[13px] font-medium text-ink">外观主题</span>
                <span className="block text-[11px] text-ink3">
                  {OPTIONS.find((option) => option.value === preference)?.label}
                </span>
              </span>
            )}
          </button>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-40">
        <DropdownMenuLabel>外观主题</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {OPTIONS.map((option) => {
          const active = preference === option.value;
          return (
            <DropdownMenuItem key={option.value} onSelect={() => setPreference(option.value)}>
              <option.icon size={14} className={cn(active ? "text-accent" : "text-ink3")} />
              <span className={cn("flex-1", active && "font-medium text-accent")}>
                {option.label}
              </span>
              {active ? <Check size={14} className="text-accent" /> : null}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );

  return menu;
}
