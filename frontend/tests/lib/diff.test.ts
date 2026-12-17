import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import {
  applyUnifiedDiff,
  splitUnifiedDiff,
} from "../../src/lib/diff";
import { parseDiffStats } from "../../src/lib/diffStats";
import {
  decodeSnapshotContents,
  languageForPath,
  reconstructDiffFiles,
} from "../../src/lib/reviewBuild";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixturePath = path.resolve(here, "../../../backend/tests/fixtures/diff_stats_cases.json");

interface FixtureCase {
  name: string;
  diff: string;
  expected: { path: string; additions: number; deletions: number }[];
}

const fixture = JSON.parse(readFileSync(fixturePath, "utf8")) as { cases: FixtureCase[] };

describe("diff stats fixture (shared with backend)", () => {
  it("has 8 cases and frontend stats match every expected entry", () => {
    expect(fixture.cases).toHaveLength(8);
    for (const item of fixture.cases) {
      expect(parseDiffStats(item.diff), item.name).toEqual(item.expected);
    }
  });

  it("unquotes git-quoted unicode paths into sections", () => {
    const quoted = fixture.cases.find((item) => item.name === "git_quoted_unicode_path")!;
    const sections = splitUnifiedDiff(quoted.diff);
    expect(sections).toHaveLength(1);
    expect(sections[0].path).toBe("sample_app/中文 文件.py");
  });

  it("splits renamed and binary files into sections", () => {
    const renamed = fixture.cases.find((item) => item.name === "renamed")!;
    const sections = splitUnifiedDiff(renamed.diff);
    expect(sections).toHaveLength(1);
    expect(sections[0].path).toBe("sample_app/new_name.py");
    expect(sections[0].oldPath).toBe("sample_app/old_name.py");

    const binary = fixture.cases.find((item) => item.name === "binary")!;
    const binarySections = splitUnifiedDiff(binary.diff);
    expect(binarySections.map((item) => item.path)).toEqual(["assets/logo.png"]);
    const rebuilt = reconstructDiffFiles(binary.diff, {});
    expect(rebuilt[0].modified).toBeNull();
    expect(rebuilt[0].error).toContain("no hunks");
  });

  it("rebuilds diff sections whose hunk counts are complete", () => {
    const renamed = fixture.cases.find((item) => item.name === "renamed")!;
    const renamedRebuilt = reconstructDiffFiles(renamed.diff, {
      "sample_app/old_name.py": "old\n",
    });
    expect(renamedRebuilt[0].modified).toBe("new\n");

    const added = fixture.cases.find((item) => item.name === "added")!;
    expect(reconstructDiffFiles(added.diff, {})[0].modified).toBe("one\ntwo\n");

    const deleted = fixture.cases.find((item) => item.name === "deleted")!;
    expect(
      reconstructDiffFiles(deleted.diff, { "sample_app/old.py": "gone\nbye\n" })[0].modified,
    ).toBe("");

    const tricky = fixture.cases.find((item) => item.name === "hunk_header_like_content")!;
    const trickyRebuilt = reconstructDiffFiles(tricky.diff, {
      "notes.txt": "keep\n-- foo\n",
    });
    expect(trickyRebuilt[0].status).toBe("M");
    expect(trickyRebuilt[0].modified).toBe("keep\n++ bar\n");
  });

  it("rejects truncated hunk counts with a rebuild error", () => {
    const modified = fixture.cases.find((item) => item.name === "modified")!;
    const rebuilt = reconstructDiffFiles(modified.diff, {
      "sample_app/models.py": "line1\nold\n",
    });
    expect(rebuilt[0].modified).toBeNull();
    expect(rebuilt[0].error).toContain("hunk line count mismatch");
  });

  it("preserves no-newline-at-EOF markers", () => {
    const eof = fixture.cases.find((item) => item.name === "no_newline_at_eof")!;
    const rebuilt = reconstructDiffFiles(eof.diff, { "README.md": "first\nsecond" });
    expect(rebuilt[0].modified).toBe("first\nsecond");
  });

  it("falls back with an error when context does not match", () => {
    const modified = fixture.cases.find((item) => item.name === "modified")!;
    const rebuilt = reconstructDiffFiles(modified.diff, {});
    expect(rebuilt[0].modified).toBeNull();
    expect(rebuilt[0].error).toContain("context line does not match");
    expect(() => applyUnifiedDiff("", "@@ -1 +1 @@\n-x\n+y\n")).toThrow(
      "removed line does not match",
    );
  });

  it("decodes snapshots and maps languages", () => {
    const encoded = Buffer.from("print('hi')\n", "utf8").toString("base64");
    expect(decodeSnapshotContents({ "a.py": encoded })).toEqual({ "a.py": "print('hi')\n" });
    expect(languageForPath("pkg/models.py")).toBe("python");
    expect(languageForPath("README.md")).toBe("markdown");
    expect(languageForPath("unknown.xyz")).toBe("plaintext");
  });
});
