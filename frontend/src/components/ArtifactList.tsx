import { Button } from "antd";

import type { ArtifactModel } from "../api/types";
import { formatBytes, shortId } from "../utils/format";
import "./ArtifactList.css";

interface ArtifactListProps {
  artifacts: ArtifactModel[];
  onDownload: (kind: string) => void;
  busyKind: string | null;
}

export function ArtifactList({ artifacts, onDownload, busyKind }: ArtifactListProps) {
  return (
    <section className="artifact-list" data-testid="artifact-list" aria-label="产物清单">
      <p className="artifact-list__kicker mono">Artifacts / 产物</p>
      {artifacts.length === 0 ? (
        <p className="artifact-list__empty">尚无产物记录</p>
      ) : (
        <ul className="artifact-list__items">
          {artifacts.map((artifact) => {
            const busy = busyKind === artifact.kind;
            return (
              <li className="artifact-list__item" key={artifact.kind}>
                <div className="artifact-list__meta">
                  <span className="artifact-list__kind mono">{artifact.kind}</span>
                  <span className="artifact-list__detail mono">
                    {formatBytes(artifact.byte_count)} · {shortId(artifact.sha256)}
                  </span>
                </div>
                <Button
                  size="small"
                  autoInsertSpace={false}
                  aria-label={`下载 ${artifact.kind}`}
                  disabled={busyKind !== null}
                  onClick={() => onDownload(artifact.kind)}
                >
                  {busy ? "下载中…" : "下载"}
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
