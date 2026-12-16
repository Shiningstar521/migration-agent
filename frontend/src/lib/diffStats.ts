import { normalizeDiffPath, stripEnding } from "./diff";

const HUNK_RE = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;

function splitLines(text: string): string[] {
  if (!text) {
    return [];
  }
  const lines: string[] = [];
  let start = 0;
  for (let index = 0; index < text.length; index += 1) {
    if (text[index] === "\n") {
      lines.push(text.slice(start, index + 1));
      start = index + 1;
    }
  }
  if (start < text.length) {
    lines.push(text.slice(start));
  }
  return lines;
}

function pathFromGitHeader(line: string): string {
  const match = /^diff --git a\/(.+?) b\/(.+)$/.exec(line);
  return match ? match[2] : "";
}

/** Stats parser mirroring backend agent/diff_stats.py (shared fixture). */
export function parseDiffStats(
  patch: string,
): { path: string; additions: number; deletions: number }[] {
  const lines = splitLines(patch).map(stripEnding);
  const result: { path: string; additions: number; deletions: number }[] = [];
  let current: { path: string; additions: number; deletions: number } | null = null;
  let oldRemaining = 0;
  let newRemaining = 0;

  for (const line of lines) {
    if (oldRemaining > 0 || newRemaining > 0) {
      if (line.startsWith("\\")) {
        continue;
      }
      if (line.startsWith("+")) {
        if (current) current.additions += 1;
        newRemaining -= 1;
      } else if (line.startsWith("-")) {
        if (current) current.deletions += 1;
        oldRemaining -= 1;
      } else if (line.startsWith(" ")) {
        oldRemaining -= 1;
        newRemaining -= 1;
      }
      continue;
    }
    if (line.startsWith("diff --git ")) {
      current = { path: pathFromGitHeader(line), additions: 0, deletions: 0 };
      result.push(current);
    } else if (line.startsWith("--- ")) {
      const oldPath = normalizeDiffPath(line.slice(4));
      if (!current) {
        current = { path: oldPath ?? "", additions: 0, deletions: 0 };
        result.push(current);
      } else if (oldPath && !current.path) {
        current.path = oldPath;
      }
    } else if (line.startsWith("+++ ")) {
      const newPath = normalizeDiffPath(line.slice(4));
      if (current && newPath) {
        current.path = newPath;
      }
    } else if (line.startsWith("rename to ")) {
      if (current) current.path = line.slice("rename to ".length).trim();
    } else if (line.startsWith("rename from ")) {
      if (current && !current.path) current.path = line.slice("rename from ".length).trim();
    } else if (line.startsWith("@@")) {
      const match = HUNK_RE.exec(line);
      if (match) {
        oldRemaining = match[2] === undefined ? 1 : Number(match[2]);
        newRemaining = match[4] === undefined ? 1 : Number(match[4]);
      }
    }
  }
  return result;
}
