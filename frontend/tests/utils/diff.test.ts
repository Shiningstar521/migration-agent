import { describe, expect, it } from "vitest";

import {
  applyUnifiedDiff,
  decodeBase64Utf8,
  decodeSnapshotContents,
  languageForPath,
  reconstructDiffFiles,
  splitUnifiedDiff,
} from "../../src/utils/diff";

const PATCH = [
  "--- a/app.py",
  "+++ b/app.py",
  "@@ -1 +1 @@",
  "-value = 1",
  "+value = 2",
  "--- /dev/null",
  "+++ b/new.py",
  "@@ -0,0 +1,2 @@",
  "+from pydantic import BaseModel",
  "+x = 1",
  "--- a/old.py",
  "+++ /dev/null",
  "@@ -1 +0,0 @@",
  "-gone = True",
  "",
].join("\n");

describe("diff reconstruction", () => {
  it("reconstructs modified, created and deleted files", () => {
    const files = reconstructDiffFiles(PATCH, {
      "app.py": "value = 1\n",
      "old.py": "gone = True\n",
    });
    expect(files.map((f) => f.path)).toEqual(["app.py", "new.py", "old.py"]);
    expect(files[0].modified).toBe("value = 2\n");
    expect(files[1].original).toBe("");
    expect(files[1].modified).toBe("from pydantic import BaseModel\nx = 1\n");
    expect(files[2].modified).toBe("");
    expect(files.every((f) => f.error === null)).toBe(true);
  });

  it("falls back per file without breaking other files", () => {
    const broken =
      "--- a/good.py\n+++ b/good.py\n@@ -1 +1 @@\n-a\n+b\n--- a/bad.py\n+++ b/bad.py\n@@ -not-a-hunk\n-x\n";
    const files = reconstructDiffFiles(broken, { "good.py": "a\n", "bad.py": "x\n" });
    expect(files.find((f) => f.path === "good.py")?.modified).toBe("b\n");
    const bad = files.find((f) => f.path === "bad.py");
    expect(bad?.modified).toBeNull();
    expect(bad?.error).toBeTruthy();
  });

  it("handles no-newline-at-EOF and base64 UTF-8", () => {
    const patch =
      "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-old\n+new\n\\ No newline at end of file\n";
    expect(applyUnifiedDiff("old", patch)).toBe("new");
    const snapshot = { "x.py": Buffer.from("变量 = 1\n").toString("base64") };
    expect(decodeSnapshotContents(snapshot)["x.py"]).toBe("变量 = 1\n");
    expect(decodeBase64Utf8(snapshot["x.py"])).toBe("变量 = 1\n");
    expect(splitUnifiedDiff(PATCH)).toHaveLength(3);
    expect(languageForPath("pkg/mod.py")).toBe("python");
  });

  it("rejects malformed hunks and mismatched context", () => {
    expect(() => applyUnifiedDiff("a\n", "--- a/a\n+++ b/a\n@@ -1 +1 @@\n-b\n+c\n")).toThrow();
    expect(() => applyUnifiedDiff("a\n", "--- a/a\n+++ b/a\nnot-a-hunk\n")).toThrow();
  });
});
