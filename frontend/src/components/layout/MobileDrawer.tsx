import type { ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";

import { cn } from "../../lib/cn";

/** Narrow-screen side drawer based on Radix Dialog (focus trap + Esc). */
export function MobileDrawer({
  open,
  onOpenChange,
  side,
  title,
  widthClass,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  side: "left" | "right";
  title: string;
  widthClass: string;
  children: ReactNode;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-[var(--overlay-mask)]" />
        <Dialog.Content
          aria-describedby={undefined}
          className={cn(
            "fixed inset-y-0 z-50 flex animate-fade-up flex-col overflow-hidden bg-sidebar shadow-[var(--shadow-popover)] focus:outline-none",
            side === "left" ? "left-0 border-r border-line" : "right-0 border-l border-line",
            widthClass,
          )}
        >
          <Dialog.Title className="sr-only">{title}</Dialog.Title>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
