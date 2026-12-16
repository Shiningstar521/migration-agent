import { Menu } from "lucide-react";

/** Shared 48px top bar for workspace pages without their own header (<1024px). */
export function WorkspaceTopBar({
  title,
  onOpenSidebar,
}: {
  title: string;
  onOpenSidebar: () => void;
}) {
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b border-line bg-bg px-3">
      <button
        type="button"
        aria-label="打开任务列表"
        onClick={onOpenSidebar}
        className="rounded-lg p-1.5 text-ink2 transition-colors hover:bg-muted"
      >
        <Menu size={18} />
      </button>
      <h1 className="truncate text-[14px] font-medium text-ink">{title}</h1>
    </header>
  );
}
