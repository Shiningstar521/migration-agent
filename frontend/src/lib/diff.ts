export type DiffRow =
  | { kind: "same"; oldNo: number; newNo: number; text: string }
  | { kind: "del"; oldNo: number; text: string }
  | { kind: "add"; newNo: number; text: string };

export interface DiffSection {
  path: string;
  oldPath: string;
  patch: string;
  status: "M" | "A" | "D";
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

export function stripEnding(line: string): string {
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

function unquoteGitPath(raw: string): string {
  const token = raw.trim();
  if (!token.startsWith('"')) {
    return token.split("\t")[0];
  }
  let end = 1;
  let escaped = false;
  while (end < token.length) {
    const char = token[end];
    if (escaped) {
      escaped = false;
    } else if (char === "\\") {
      escaped = true;
    } else if (char === '"') {
      break;
    }
    end += 1;
  }
  const body = token.slice(1, end < token.length ? end : token.length);
  const encoder = new TextEncoder();
  const bytes: number[] = [];
  const simple: Record<string, number> = {
    a: 7,
    b: 8,
    t: 9,
    n: 10,
    v: 11,
    f: 12,
    r: 13,
    '"': 34,
    "\\": 92,
  };
  let index = 0;
  while (index < body.length) {
    const char = body[index];
    if (char !== "\\") {
      const codePoint = body.codePointAt(index)!;
      const symbol = String.fromCodePoint(codePoint);
      bytes.push(...encoder.encode(symbol));
      index += symbol.length;
      continue;
    }
    index += 1;
    if (index >= body.length) {
      bytes.push(92);
      break;
    }
    const escape = body[index];
    index += 1;
    if (escape in simple) {
      bytes.push(simple[escape]);
    } else if (escape >= "0" && escape <= "7") {
      let digits = escape;
      while (digits.length < 3 && index < body.length && body[index] >= "0" && body[index] <= "7") {
        digits += body[index];
        index += 1;
      }
      bytes.push(parseInt(digits, 8) & 0xff);
    } else {
      bytes.push(...encoder.encode(`\\${escape}`));
    }
  }
  return new TextDecoder().decode(new Uint8Array(bytes));
}

export function normalizeDiffPath(raw: string): string | null {
  const token = unquoteGitPath(raw);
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

function takeGitToken(text: string): [string, string] {
  const value = text.trimStart();
  if (!value) {
    return ["", ""];
  }
  if (value.startsWith('"')) {
    let escaped = false;
    for (let index = 1; index < value.length; index += 1) {
      const char = value[index];
      if (escaped) {
        escaped = false;
      } else if (char === "\\") {
        escaped = true;
      } else if (char === '"') {
        return [value.slice(0, index + 1), value.slice(index + 1).trimStart()];
      }
    }
    return [value, ""];
  }
  const match = /^(\S+)\s*(.*)$/.exec(value);
  return match ? [match[1], match[2]] : ["", ""];
}

function pathFromGitHeader(line: string): string {
  const [left, remainder] = takeGitToken(line.slice("diff --git ".length));
  const [right] = takeGitToken(remainder);
  return normalizeDiffPath(right || left) ?? "";
}

/** Split a unified diff into per-file sections (supports binary and renames). */
export function splitUnifiedDiff(patch: string): DiffSection[] {
  const lines = splitLinesWithEndings(patch);
  const sections: DiffSection[] = [];
  let start: number | null = null;
  let fallbackPath = "";
  let oldPath: string | null = null;
  let newPath: string | null = null;
  let oldIsNull = false;
  let newIsNull = false;
  let markerStatus: "M" | "A" | "D" | null = null;
  let sawFileHeaders = false;
  let oldRemaining = 0;
  let newRemaining = 0;

  const flush = (end: number) => {
    if (start === null) {
      return;
    }
    const path = newPath ?? oldPath ?? fallbackPath;
    const sectionPatch = lines.slice(start, end).join("");
    if (path && sectionPatch.trim()) {
      const status: "M" | "A" | "D" = newIsNull
        ? "D"
        : oldIsNull
          ? "A"
          : (markerStatus ?? "M");
      sections.push({ path, oldPath: oldPath ?? path, patch: sectionPatch, status });
    }
    start = null;
    fallbackPath = "";
    oldPath = null;
    newPath = null;
    oldIsNull = false;
    newIsNull = false;
    markerStatus = null;
    sawFileHeaders = false;
    oldRemaining = 0;
    newRemaining = 0;
  };

  for (let index = 0; index < lines.length; index += 1) {
    const line = stripEnding(lines[index]);
    const next = index + 1 < lines.length ? stripEnding(lines[index + 1]) : "";
    if (oldRemaining > 0 || newRemaining > 0) {
      if (line.startsWith("\\")) {
        continue;
      }
      if (line.startsWith("+")) {
        newRemaining -= 1;
      } else if (line.startsWith("-")) {
        oldRemaining -= 1;
      } else if (line.startsWith(" ")) {
        oldRemaining -= 1;
        newRemaining -= 1;
      }
      continue;
    }
    if (line.startsWith("diff --git ")) {
      flush(index);
      start = index;
      fallbackPath = pathFromGitHeader(line);
      sawFileHeaders = false;
      continue;
    }
    if (line.startsWith("--- ") && next.startsWith("+++ ")) {
      if (start === null || (sawFileHeaders && !fallbackPath)) {
        flush(index);
        start = index;
      }
      sawFileHeaders = true;
      oldPath = normalizeDiffPath(line.slice(4));
      oldIsNull = oldPath === null;
      newPath = normalizeDiffPath(next.slice(4));
      newIsNull = newPath === null;
      index += 1;
      continue;
    }
    if (start === null) {
      continue;
    }
    if (line.startsWith("new file mode")) {
      markerStatus = "A";
    } else if (line.startsWith("deleted file mode")) {
      markerStatus = "D";
    } else if (line.startsWith("rename from ")) {
      oldPath = unquoteGitPath(line.slice("rename from ".length));
    } else if (line.startsWith("rename to ")) {
      newPath = unquoteGitPath(line.slice("rename to ".length));
    } else if (line.startsWith("--- ")) {
      oldPath = normalizeDiffPath(line.slice(4));
      oldIsNull = oldPath === null;
    } else if (line.startsWith("+++ ")) {
      newPath = normalizeDiffPath(line.slice(4));
      newIsNull = newPath === null;
    } else if (line.startsWith("@@")) {
      const header = parseHunkHeader(line);
      oldRemaining = header.oldCount;
      newRemaining = header.newCount;
    }
  }
  flush(lines.length);
  return sections;
}

export function applyUnifiedDiff(originalText: string, patch: string): string {
  const patchLines = splitLinesWithEndings(patch).map(stripEnding);
  const original = toLineItems(originalText);
  const output: LineItem[] = [];
  let oldIndex = 0;
  let index = 0;
  let sawHunk = false;
  let lastOutput: LineItem | null = null;
  let lastOp: string | null = null;

  while (index < patchLines.length) {
    const line = patchLines[index];
    if (!line.startsWith("@@")) {
      index += 1;
      continue;
    }
    const header = parseHunkHeader(line);
    sawHunk = true;
    index += 1;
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
    let oldRemaining = header.oldCount;
    let newRemaining = header.newCount;
    lastOutput = null;
    lastOp = null;
    while (index < patchLines.length) {
      const body = patchLines[index];
      if (body.startsWith("\\")) {
        if ((lastOp === "+" || lastOp === " ") && lastOutput) {
          lastOutput.ending = "";
        }
        index += 1;
        continue;
      }
      if (oldRemaining <= 0 && newRemaining <= 0) {
        break;
      }
      if (body.startsWith("@@") || body.startsWith("diff --git")) {
        break;
      }
      const op = body[0];
      const content = body.slice(1);
      if (op === " ") {
        if (oldIndex >= original.length || original[oldIndex].content !== content) {
          throw new Error("context line does not match original");
        }
        const item = original[oldIndex];
        output.push(item);
        lastOutput = item;
        oldIndex += 1;
        oldRemaining -= 1;
        newRemaining -= 1;
      } else if (op === "-") {
        if (oldIndex >= original.length || original[oldIndex].content !== content) {
          throw new Error("removed line does not match original");
        }
        oldIndex += 1;
        oldRemaining -= 1;
      } else if (op === "+") {
        const item: LineItem = { content, ending: "\n" };
        output.push(item);
        lastOutput = item;
        newRemaining -= 1;
      } else {
        throw new Error(`unexpected hunk line: ${body}`);
      }
      lastOp = op;
      index += 1;
    }
    if (oldRemaining !== 0 || newRemaining !== 0) {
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
