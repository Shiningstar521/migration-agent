import type { ReviewFileView } from "../../api/types";
import { cn } from "../../lib/cn";

const STATUS_BADGE: Record<ReviewFileView["status"], string> = {
  M: "bg-warning-soft text-warning",
  A: "bg-success-soft text-success",
  D: "bg-danger-soft text-danger",
};

export function ReviewFileList({
  files,
  stats,
  selectedPath,
  onSelect,
  totalAdditions,
  totalDeletions,
  validationReturnCode,
  artifactCount,
}: {
  files: ReviewFileView[];
  stats: Map<string, { additions: number; deletions: number }>;
  selectedPath: string;
  onSelect: (path: string) => void;
  totalAdditions: number;
  totalDeletions: number;
  validationReturnCode: number | string;
  artifactCount: number;
}) {
  const filename = (path: string) => path.split("/").pop() ?? path;
  const jump = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <>
      <aside className="hidden w-[240px] shrink-0 flex-col border-r border-line bg-sidebar/70 p-3 lg:flex">
        <p className="px-1.5 pb-2 text-[11px] font-medium uppercase tracking-wide text-ink3">
          变更文件 · {files.length}
        </p>
        <div className="space-y-1 overflow-y-auto">
          {files.map((file) => {
            const fileStats = stats.get(file.path);
            const active = file.path === selectedPath;
            return (
              <button
                key={file.path}
                type="button"
                onClick={() => onSelect(file.path)}
                className={cn(
                  "block w-full rounded-xl px-2.5 py-2 text-left transition-colors",
                  active
                    ? "border border-line bg-surface"
                    : "border border-transparent hover:bg-muted/70",
                )}
              >
                <div className="flex items-center gap-2">
                  <span
                    className={cn(
                      "flex h-4 w-4 shrink-0 items-center justify-center rounded font-mono text-[10px] font-semibold",
                      STATUS_BADGE[file.status],
                    )}
                  >
                    {file.status}
                  </span>
                  <span className="truncate font-mono text-[12px] text-ink" title={file.path}>
                    {file.path}
                  </span>
                </div>
                <div className="mt-1 pl-6 font-mono text-[11px] tabular-nums">
                  <span className="text-success">+{fileStats?.additions ?? 0}</span>{" "}
                  <span className="text-danger">-{fileStats?.deletions ?? 0}</span>
                </div>
              </button>
            );
          })}
        </div>

        <div className="mt-auto space-y-2 pt-3">
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={() => jump("review-validation")}
              className="flex-1 rounded-lg border border-line bg-surface px-2 py-1.5 text-[12px] text-ink2 hover:bg-muted"
            >
              验收结果
            </button>
            <button
              type="button"
              onClick={() => jump("review-artifacts")}
              className="flex-1 rounded-lg border border-line bg-surface px-2 py-1.5 text-[12px] text-ink2 hover:bg-muted"
            >
              产物清单
            </button>
          </div>
          <div className="space-y-1.5 rounded-xl border border-line bg-surface p-3 text-[11.5px] text-ink3">
            <p className="flex justify-between">
              <span>总变更</span>
              <span className="font-mono tabular-nums">
                <span className="text-success">+{totalAdditions}</span>{" "}
                <span className="text-danger">-{totalDeletions}</span>
              </span>
            </p>
            <p className="flex justify-between">
              <span>验收返回码</span>
              <span className="font-mono text-ink2">{validationReturnCode}</span>
            </p>
            <p className="flex justify-between">
              <span>产物数量</span>
              <span className="font-mono text-ink2">{artifactCount}</span>
            </p>
          </div>
        </div>
      </aside>

      <div className="shrink-0 border-b border-line bg-sidebar/70 px-3 py-2 lg:hidden">
        <div className="flex gap-1.5 overflow-x-auto pb-1">
          {files.map((file) => {
            const active = file.path === selectedPath;
            return (
              <button
                key={file.path}
                type="button"
                onClick={() => onSelect(file.path)}
                className={cn(
                  "flex shrink-0 items-center gap-1.5 rounded-lg border px-2 py-1 font-mono text-[11.5px]",
                  active
                    ? "border-line bg-surface text-ink"
                    : "border-transparent bg-transparent text-ink2",
                )}
                title={file.path}
              >
                <span
                  className={cn(
                    "flex h-4 w-4 items-center justify-center rounded text-[10px] font-semibold",
                    STATUS_BADGE[file.status],
                  )}
                >
                  {file.status}
                </span>
                {filename(file.path)}
              </button>
            );
          })}
        </div>
      </div>
    </>
  );
}
