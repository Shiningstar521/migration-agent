import type { ReactNode } from "react";
import * as CollapsiblePrimitive from "@radix-ui/react-collapsible";
import { ChevronDown } from "lucide-react";

import { cn } from "../../lib/cn";

/** Controlled disclosure section with a chevron trigger. */
export function Disclosure({
  label,
  open,
  onOpenChange,
  children,
}: {
  label: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}) {
  return (
    <CollapsiblePrimitive.Root open={open} onOpenChange={onOpenChange}>
      <CollapsiblePrimitive.Trigger className="flex items-center gap-1.5 text-[13px] font-medium text-ink2 hover:text-ink">
        <ChevronDown size={15} className={cn("transition-transform", open && "rotate-180")} />
        {label}
      </CollapsiblePrimitive.Trigger>
      <CollapsiblePrimitive.Content>{children}</CollapsiblePrimitive.Content>
    </CollapsiblePrimitive.Root>
  );
}
