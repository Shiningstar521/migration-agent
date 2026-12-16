import { applyUnifiedDiff, splitUnifiedDiff } from "./diff";

export interface ReconstructedDiffFile {
  path: string;
  oldPath: string;
  status: "M" | "A" | "D";
  patch: string;
  original: string;
  modified: string | null;
  error: string | null;
}

export function decodeBase64Utf8(encoded: string): string {
  const binary = atob(encoded);
  const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
  return new TextDecoder("utf-8").decode(bytes);
}

export function decodeSnapshotContents(contents: Record<string, string>): Record<string, string> {
  const decoded: Record<string, string> = {};
  for (const [path, encoded] of Object.entries(contents)) {
    decoded[path] = decodeBase64Utf8(encoded);
  }
  return decoded;
}

/** Rebuild per-file before/after contents; failures keep raw patch fallback. */
export function reconstructDiffFiles(
  patch: string,
  originalFiles: Record<string, string>,
): ReconstructedDiffFile[] {
  return splitUnifiedDiff(patch).map((section) => {
    const original = originalFiles[section.oldPath] ?? originalFiles[section.path] ?? "";
    try {
      return {
        path: section.path,
        oldPath: section.oldPath,
        status: section.status,
        patch: section.patch,
        original,
        modified: applyUnifiedDiff(original, section.patch),
        error: null,
      };
    } catch (error) {
      return {
        path: section.path,
        oldPath: section.oldPath,
        status: section.status,
        patch: section.patch,
        original,
        modified: null,
        error: error instanceof Error ? error.message : String(error),
      };
    }
  });
}

const LANGUAGES: Record<string, string> = {
  py: "python",
  pyi: "python",
  ts: "typescript",
  tsx: "typescript",
  js: "javascript",
  jsx: "javascript",
  json: "json",
  md: "markdown",
  toml: "ini",
  ini: "ini",
  cfg: "ini",
};

export function languageForPath(path: string): string {
  const name = path.split("/").pop() ?? path;
  const dot = name.lastIndexOf(".");
  if (dot === -1 || dot === name.length - 1) {
    return "plaintext";
  }
  return LANGUAGES[name.slice(dot + 1).toLowerCase()] ?? "plaintext";
}
