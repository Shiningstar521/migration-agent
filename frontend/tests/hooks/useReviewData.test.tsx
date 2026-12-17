import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import { fetchArtifactText, getReviewSummary } from "../../src/api/endpoints";
import { useReviewData } from "../../src/hooks/useReviewData";
import { reviewSummary } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getReviewSummary: vi.fn(),
  fetchArtifactText: vi.fn(),
}));

function snapshotText() {
  return JSON.stringify({
    schema_version: 1,
    files: {},
    contents: {
      "app.py": Buffer.from("old\n", "utf8").toString("base64"),
    },
  });
}

const diffText = ["--- a/app.py", "+++ b/app.py", "@@ -1 +1 @@", "-old", "+new", ""].join("\n");

describe("useReviewData", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("loads the summary, diff and snapshot artifacts together", async () => {
    vi.mocked(getReviewSummary).mockResolvedValue(reviewSummary({ run_id: "r1" }));
    vi.mocked(fetchArtifactText).mockImplementation(async (_runId, kind) => {
      if (kind === "diff") {
        return diffText;
      }
      if (kind === "initial_snapshot") {
        return snapshotText();
      }
      return JSON.stringify({
        validation: { passed: true, returncode: 0, stdout: "2 passed", stderr: "" },
      });
    });
    const { result } = renderHook(() => useReviewData("r1"));

    await waitFor(() => expect(result.current.data?.summary.run_id).toBe("r1"));
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
    expect(result.current.data?.files).toHaveLength(1);
    expect(result.current.data?.files[0].path).toBe("app.py");
    expect(result.current.data?.files[0].original).toBe("old\n");
    expect(result.current.data?.files[0].modified).toBe("new\n");
    expect(result.current.data?.warnings).toEqual([]);
  });

  it("aborts the previous run request and ignores its late response", async () => {
    let resolveFirst!: (value: ReturnType<typeof reviewSummary>) => void;
    let firstSignal: AbortSignal | undefined;
    vi.mocked(getReviewSummary).mockImplementation((runId, signal) => {
      if (runId === "r1") {
        firstSignal = signal;
        return new Promise((resolve) => {
          resolveFirst = resolve;
        });
      }
      return Promise.resolve(reviewSummary({ run_id: "r2", changed_files: [] }));
    });
    vi.mocked(fetchArtifactText).mockImplementation(async (_runId, kind) => {
      if (kind === "diff") {
        return "";
      }
      if (kind === "initial_snapshot") {
        return JSON.stringify({ contents: {} });
      }
      return JSON.stringify({ validation: { passed: true, returncode: 0 } });
    });
    const { result, rerender } = renderHook(({ runId }: { runId: string }) => useReviewData(runId), {
      initialProps: { runId: "r1" },
    });
    await waitFor(() => expect(getReviewSummary).toHaveBeenCalledWith("r1", expect.any(AbortSignal)));

    rerender({ runId: "r2" });
    await waitFor(() => expect(result.current.data?.summary.run_id).toBe("r2"));
    expect(firstSignal?.aborted).toBe(true);

    await act(async () => {
      resolveFirst(
        reviewSummary({
          run_id: "r1",
          changed_files: [{ path: "stale.py", additions: 1, deletions: 0 }],
        }),
      );
      await Promise.resolve();
    });
    expect(result.current.data?.summary.run_id).toBe("r2");
    expect(result.current.data?.files).toEqual([]);
  });

  it("reports summary failures and recovers on reload", async () => {
    vi.mocked(getReviewSummary)
      .mockRejectedValueOnce(new Error("review down"))
      .mockResolvedValueOnce(reviewSummary({ run_id: "r1" }));
    vi.mocked(fetchArtifactText).mockRejectedValue(
      new ApiClientError(404, "not_found", "missing artifact"),
    );
    const { result } = renderHook(() => useReviewData("r1"));

    await waitFor(() => expect(result.current.error).toBe("review down"));
    expect(result.current.data).toBeNull();

    act(() => {
      result.current.reload();
    });
    await waitFor(() => expect(result.current.data?.summary.run_id).toBe("r1"));
    expect(result.current.error).toBeNull();
    expect(result.current.data?.warnings.length).toBeGreaterThan(0);
  });

  it("stays idle without a selected run", () => {
    const { result } = renderHook(() => useReviewData(null));
    expect(result.current.loading).toBe(false);
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBeNull();
    expect(getReviewSummary).not.toHaveBeenCalled();
  });
});
