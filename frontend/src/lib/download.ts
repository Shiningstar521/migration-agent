import { fetchArtifactBlob } from "../api/endpoints";
import type { ArtifactModel } from "../api/types";

export function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export async function downloadArtifact(
  runId: string,
  kind: string,
  filename: string,
): Promise<void> {
  const blob = await fetchArtifactBlob(runId, kind);
  triggerDownload(blob, filename);
}

export function artifactFilename(artifact: ArtifactModel): string {
  const parts = artifact.relative_path.split("/");
  return parts[parts.length - 1] || artifact.kind;
}
