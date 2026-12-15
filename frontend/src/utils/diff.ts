export interface DiffFileView {
  path: string;
  patch: string;
  original: string;
  modified: string | null;
  error: string | null;
}

interface LineItem {
  content: string;
  ending: string;
}

interface HunkHeader {
  oldStart: number;
  oldCount: number;
  newStart: number;
  newCount: number;
}

const HUNK_RE = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;

function stripEnding(line: string): string {
  return line.replace(/\r?\n$/, "");
}

function splitLinesWithEndings(text: string): string[] {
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

function toLineItems(text: string): LineItem[] {
  return splitLinesWithEndings(text).map((raw) => {
    if (raw.endsWith("\r\n")) {
      return { content: raw.slice(0, -2), ending: "\r\n" };
    }
    if (raw.endsWith("\n")) {
      return { content: raw.slice(0, -1), ending: "\n" };
    }
    return { content: raw, ending: "" };
  });
}

function normalizeDiffPath(raw: string): string | null {
  const token = raw.trim().split("\t")[0];
  if (!token || token === "/dev/null") {
    return null;
  }
  if (token.startsWith("a/") || token.startsWith("b/")) {
    return token.slice(2);
  }
  return token;
}

function parseHunkHeader(line: string): HunkHeader {
  const match = HUNK_RE.exec(line);
  if (!match) {
    throw new Error(`invalid hunk header: ${line}`);
  }
  return {
    oldStart: Number(match[1]),
    oldCount: match[2] === undefined ? 1 : Number(match[2]),
    newStart: Number(match[3]),
    newCount: match[4] === undefined ? 1 : Number(match[4]),
  };
}

export function decodeBase64Utf8(encoded: string): string {
  const binary = atob(encoded);
  const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
  return new TextDecoder("utf-8").decode(bytes);
}

export function decodeSnapshotContents(
  contents: Record<string, string>,
): Record<string, string> {
  const decoded: Record<string, string> = {};
  for (const [path, encoded] of Object.entries(contents)) {
    decoded[path] = decodeBase64Utf8(encoded);
  }
  return decoded;
}

export function splitUnifiedDiff(patch: string): { path: string; patch: string }[] {
  const lines = splitLinesWithEndings(patch);
  const sections: { path: string; patch: string }[] = [];
  let currentStart: number | null = null;
  let currentPath = "";
  let index = 0;
  const flush = (end: number) => {
    if (currentStart === null) {
      return;
    }
    const text = lines.slice(currentStart, end).join("");
    if (text.trim()) {
      sections.push({ path: currentPath, patch: text });
    }
    currentStart = null;
  };
  while (index < lines.length) {
    const line = stripEnding(lines[index]);
    const next = index + 1 < lines.length ? stripEnding(lines[index + 1]) : "";
    if (line.startsWith("--- ") && next.startsWith("+++ ")) {
      flush(index);
      const oldPath = normalizeDiffPath(line.slice(4));
      const newPath = normalizeDiffPath(next.slice(4));
      const path = newPath ?? oldPath;
      if (path) {
        currentPath = path;
        currentStart = index;
      }
      index += 2;
      continue;
    }
    index += 1;
  }
  flush(lines.length);
  return sections;
}

export function applyUnifiedDiff(originalText: string, patch: string): string {
  const patchLines = splitLinesWithEndings(patch).map(stripEnding);
  const original = toLineItems(originalText);
  const output: LineItem[] = [];
  let oldIndex = 0;
  let patchIndex = 0;
  let sawHunk = false;

  while (patchIndex < patchLines.length && !patchLines[patchIndex].startsWith("@@")) {
    const line = patchLines[patchIndex];
    const isHeader =
      line.startsWith("--- ") ||
      line.startsWith("+++ ") ||
      line.startsWith("diff ") ||
      line === "";
    if (!isHeader) {
      throw new Error(`unexpected diff header: ${line}`);
    }
    patchIndex += 1;
  }

  while (patchIndex < patchLines.length) {
    const line = patchLines[patchIndex];
    const next = patchLines[patchIndex + 1];
    if (line.startsWith("--- ") && next?.startsWith("+++ ")) {
      break;
    }
    if (!line.startsWith("@@")) {
      throw new Error(`unexpected diff line: ${line}`);
    }
    const header = parseHunkHeader(line);
    sawHunk = true;
    patchIndex += 1;
    const targetIndex = header.oldCount === 0 ? header.oldStart : header.oldStart - 1;
    if (targetIndex < oldIndex) {
      throw new Error("overlapping hunks");
    }
    while (oldIndex < targetIndex) {
      if (oldIndex >= original.length) {
        throw new Error("hunk starts past end of file");
      }
      output.push(original[oldIndex]);
      oldIndex += 1;
    }
    let oldSeen = 0;
    let newSeen = 0;
    let previousOp: string | null = null;
    let lastOutput: LineItem | null = null;
    while (patchIndex < patchLines.length) {
      const bodyLine = patchLines[patchIndex];
      if (bodyLine.startsWith("@@")) {
        break;
      }
      const following = patchLines[patchIndex + 1];
      if (bodyLine.startsWith("--- ") && following?.startsWith("+++ ")) {
        break;
      }
      const op = bodyLine[0];
      if (op === "\\") {
        if ((previousOp === "+" || previousOp === " ") && lastOutput) {
          lastOutput.ending = "";
        }
        patchIndex += 1;
        continue;
      }
      if (op !== " " && op !== "-" && op !== "+") {
        throw new Error(`unexpected hunk line: ${bodyLine}`);
      }
      const content = bodyLine.slice(1);
      if (op === " ") {
        if (oldIndex >= original.length || original[oldIndex].content !== content) {
          throw new Error("context line does not match original");
        }
        const item = original[oldIndex];
        output.push(item);
        lastOutput = item;
        oldIndex += 1;
        oldSeen += 1;
        newSeen += 1;
      } else if (op === "-") {
        if (oldIndex >= original.length || original[oldIndex].content !== content) {
          throw new Error("removed line does not match original");
        }
        oldIndex += 1;
        oldSeen += 1;
      } else {
        const item: LineItem = { content, ending: "\n" };
        output.push(item);
        lastOutput = item;
        newSeen += 1;
      }
      previousOp = op;
      patchIndex += 1;
    }
    if (oldSeen !== header.oldCount || newSeen !== header.newCount) {
      throw new Error("hunk line count mismatch");
    }
  }
  if (!sawHunk) {
    throw new Error("diff has no hunks");
  }
  while (oldIndex < original.length) {
    output.push(original[oldIndex]);
    oldIndex += 1;
  }
  return output.map((item) => item.content + item.ending).join("");
}

export function reconstructDiffFiles(
  patch: string,
  originalFiles: Record<string, string>,
): DiffFileView[] {
  return splitUnifiedDiff(patch).map((file) => {
    const original = originalFiles[file.path] ?? "";
    try {
      return {
        path: file.path,
        patch: file.patch,
        original,
        modified: applyUnifiedDiff(original, file.patch),
        error: null,
      };
    } catch (error) {
      return {
        path: file.path,
        patch: file.patch,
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
