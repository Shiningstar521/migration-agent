import { Download, Package } from "lucide-react";

import type { ArtifactModel } from "../../api/types";
import { artifactFilename } from "../../lib/download";
import { formatBytes } from "../../lib/format";

export function ArtifactList({
  artifacts,
  onDownload,
  downloadingKind,
}: {
  artifacts: ArtifactModel[];
  onDownload: (artifact: ArtifactModel) => void;
  downloadingKind: string | null;
}) {
  return (
    <section id="review-artifacts" className="rounded-xl border border-line bg-surface p-4">
      <h3 className="flex items-center gap-2 text-[13.5px] font-semibold text-ink">
        <Package size={16} className="text-ink3" />
        产物清单
        <span className="text-[11.5px] font-normal text-ink3">{artifacts.length} 个</span>
      </h3>
      <div className="mt-3 divide-y divide-line/70">
        {artifacts.map((artifact) => {
          const filename = artifactFilename(artifact);
          return (
            <div key={`${artifact.kind}-${artifact.relative_path}`} className="flex items-center gap-3 py-2 text-[12px]">
              <span className="w-32 shrink-0 truncate rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] text-ink2">
                {artifact.kind}
              </span>
              <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-ink">{filename}</span>
              <span className="hidden w-20 shrink-0 text-right tabular-nums text-ink3 sm:inline">
                {formatBytes(artifact.byte_count)}
              </span>
              <span className="hidden w-28 shrink-0 truncate text-right font-mono text-[11px] text-ink3 md:inline">
                sha256 {artifact.sha256.slice(0, 12)}…
              </span>
              <button
                type="button"
                onClick={() => onDownload(artifact)}
                disabled={downloadingKind === artifact.kind}
                title={`下载 ${filename}`}
                aria-label={`下载 ${filename}`}
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-ink2 transition-colors hover:bg-muted disabled:opacity-40"
              >
                <Download size={14} />
              </button>
            </div>
          );
        })}
      </div>
    </section>
  );
}
