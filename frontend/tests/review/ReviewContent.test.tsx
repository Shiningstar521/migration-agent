import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import {
  fetchArtifactText,
  getReviewSummary,
  getTask,
} from "../../src/api/endpoints";
import { ReviewContent } from "../../src/components/review/ReviewContent";
import { downloadArtifact } from "../../src/lib/download";
import { ReviewPage } from "../../src/pages/ReviewPage";
import { reviewSummary, taskResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getReviewSummary: vi.fn(),
  fetchArtifactText: vi.fn(),
  getTask: vi.fn(),
}));

vi.mock("../../src/lib/download", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/lib/download")>();
  return { ...actual, downloadArtifact: vi.fn() };
});

const diffText = [
  "--- a/sample_app/models.py",
  "+++ b/sample_app/models.py",
  "@@ -1,2 +1,2 @@",
  " old",
  "-x",
  "+y",
  "--- a/sample_app/schemas.py",
  "+++ b/sample_app/schemas.py",
  "@@ -1 +1 @@",
  "-a",
  "+b",
  "",
].join("\n");

function snapshotText() {
  return JSON.stringify({
    schema_version: 1,
    files: {},
    contents: {
      "sample_app/models.py": Buffer.from("old\nx\n", "utf8").toString("base64"),
      "sample_app/schemas.py": Buffer.from("a\n", "utf8").toString("base64"),
    },
  });
}

function setArtifactsOk() {
  vi.mocked(fetchArtifactText).mockImplementation(async (_runId, kind) => {
    if (kind === "diff") {
      return diffText;
    }
    if (kind === "initial_snapshot") {
      return snapshotText();
    }
    if (kind === "result") {
      return JSON.stringify({
        validation: { passed: true, returncode: 0, stdout: "2 passed", stderr: "" },
      });
    }
    throw new ApiClientError(404, "not_found", "missing");
  });
}

const summary = reviewSummary({
  changed_files: [
    { path: "sample_app/models.py", additions: 1, deletions: 1 },
    { path: "sample_app/schemas.py", additions: 1, deletions: 1 },
  ],
  total_additions: 2,
  total_deletions: 2,
  validation: { passed: true, returncode: 0, stdout: "2 passed", stderr: "" },
  artifacts: [
    { kind: "diff", relative_path: "artifacts/agent.diff", sha256: "abc123def456", byte_count: 512 },
    { kind: "result", relative_path: "artifacts/agent-result.json", sha256: "def456abc123", byte_count: 1024 },
    { kind: "initial_snapshot", relative_path: "artifacts/initial-snapshot.json", sha256: "aaa111bbb222", byte_count: 2048 },
  ],
});

describe("ReviewContent", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders files, switches diff modes/file, toggles folding and exports the patch", async () => {
    vi.mocked(getReviewSummary).mockResolvedValue(summary);
    setArtifactsOk();
    vi.mocked(downloadArtifact).mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ReviewContent runId="r1" onClose={() => undefined} />);

    expect(await screen.findByText("结果审查")).toBeInTheDocument();
    expect(await screen.findByTestId("monaco-diff")).toHaveAttribute("data-mode", "split");
    expect(screen.getByText("变更文件 · 2")).toBeInTheDocument();
    expect(screen.getAllByText("验收通过").length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: "内联" }));
    expect(screen.getByTestId("monaco-diff")).toHaveAttribute("data-mode", "inline");
    await user.click(screen.getByRole("button", { name: /折叠未更改区域/ }));
    expect(screen.getByTestId("monaco-diff")).toHaveAttribute("data-collapse", "true");

    const fileButtons = screen.getAllByRole("button", { name: /schemas\.py/ });
    await user.click(fileButtons[0]);
    await waitFor(() => expect(screen.getByTestId("monaco-modified")).toHaveTextContent("b"));
    expect(screen.getByTestId("monaco-original")).toHaveTextContent("a");

    await user.click(screen.getByRole("button", { name: /导出补丁/ }));
    await waitFor(() =>
      expect(downloadArtifact).toHaveBeenCalledWith("r1", "diff", "agent.diff"),
    );
  });

  it("shows warning banners for missing artifacts", async () => {
    vi.mocked(getReviewSummary).mockResolvedValue(
      reviewSummary({ changed_files: [], total_additions: 0, total_deletions: 0, artifacts: [], validation: null }),
    );
    vi.mocked(fetchArtifactText).mockRejectedValue(
      new ApiClientError(404, "not_found", "artifact not found"),
    );
    render(<ReviewContent runId="r1" onClose={() => undefined} />);
    expect(await screen.findByText(/缺少补丁产物（agent\.diff）/)).toBeInTheDocument();
    expect(screen.getByText(/缺少初始快照产物/)).toBeInTheDocument();
    expect(screen.getByText(/缺少结果产物/)).toBeInTheDocument();
    expect(screen.getByText("没有可审查的代码差异。")).toBeInTheDocument();
  });

  it("degrades malformed snapshot/result artifacts to warnings instead of failing the page", async () => {
    vi.mocked(getReviewSummary).mockResolvedValue(
      reviewSummary({ validation: null, artifacts: summary.artifacts }),
    );
    vi.mocked(fetchArtifactText).mockImplementation(async (_runId, kind) => {
      if (kind === "diff") {
        return diffText;
      }
      if (kind === "initial_snapshot" || kind === "result") {
        return "{not-valid-json";
      }
      throw new ApiClientError(404, "not_found", "missing");
    });
    render(<ReviewContent runId="r1" onClose={() => undefined} />);
    expect(
      await screen.findByText("初始快照产物无法解析，部分文件将回退为原始补丁文本。"),
    ).toBeInTheDocument();
    expect(screen.getByText("结果产物无法解析，验收输出可能不完整。")).toBeInTheDocument();
    expect(screen.queryByText("加载审查数据失败")).not.toBeInTheDocument();
    expect(screen.getByText(/无法重建该文件的对比视图/)).toBeInTheDocument();
  });

  it("shows an inline error when exporting fails", async () => {
    vi.mocked(getReviewSummary).mockResolvedValue(summary);
    setArtifactsOk();
    vi.mocked(downloadArtifact).mockRejectedValue(new Error("download failed"));
    const user = userEvent.setup();
    render(<ReviewContent runId="r1" onClose={() => undefined} />);
    await screen.findByTestId("monaco-diff");
    await user.click(screen.getByRole("button", { name: /导出补丁/ }));
    expect(await screen.findByText("download failed")).toBeInTheDocument();
  });

  it("treats validation.passed=false as failed even when returncode is 0", async () => {
    vi.mocked(getReviewSummary).mockResolvedValue(
      reviewSummary({
        validation: { passed: false, returncode: 0, stdout: "failed", stderr: "" },
      }),
    );
    setArtifactsOk();
    render(<ReviewContent runId="r1" onClose={() => undefined} />);
    expect((await screen.findAllByText("验收未通过")).length).toBeGreaterThan(0);
    expect(screen.queryByText("验收通过")).not.toBeInTheDocument();
  });

  it("reloads data when switching runs and clears old data while loading", async () => {
    const resolvers: ((value: ReturnType<typeof reviewSummary>) => void)[] = [];
    vi.mocked(getReviewSummary).mockImplementation((runId) => {
      if (runId === "r1") {
        return Promise.resolve(
          reviewSummary({
            run_id: "r1",
            changed_files: [{ path: "r1.py", additions: 2, deletions: 0 }],
          }),
        );
      }
      return new Promise((resolve) => {
        resolvers.push(resolve);
      });
    });
    setArtifactsOk();
    const { rerender } = render(<ReviewContent runId="r1" onClose={() => undefined} />);
    await waitFor(() => expect(getReviewSummary).toHaveBeenCalledWith("r1", expect.any(AbortSignal)));
    expect(await screen.findByText("变更文件 · 2")).toBeInTheDocument();
    rerender(<ReviewContent runId="r2" onClose={() => undefined} />);
    await waitFor(() => expect(getReviewSummary).toHaveBeenCalledWith("r2", expect.any(AbortSignal)));
    expect(await screen.findByText("加载审查数据…")).toBeInTheDocument();
    expect(screen.queryByText("变更文件 · 2")).not.toBeInTheDocument();
    resolvers[0]?.(
      reviewSummary({
        run_id: "r2",
        changed_files: [{ path: "r2.py", additions: 0, deletions: 1 }],
      }),
    );
    await waitFor(() => expect(screen.queryByText("加载审查数据…")).not.toBeInTheDocument());
  });
});

function TaskLocation() {
  const location = useLocation();
  return <div>task-location:{location.search}</div>;
}

describe("ReviewPage run selection", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("defaults to the latest finished run and returns with ?run=, honoring explicit ?run=", async () => {
    vi.mocked(getTask).mockResolvedValue(
      taskResponse({ id: "t1" }, [
        { id: "r1", status: "succeeded", finished_at: "2026-01-01T00:10:00Z" },
        { id: "r2", status: "failed", finished_at: "2026-01-01T00:20:00Z", stop_reason: "model_call_limit" },
      ]),
    );
    vi.mocked(getReviewSummary).mockImplementation(async (runId) =>
      reviewSummary({ run_id: runId, status: runId === "r1" ? "succeeded" : "failed" }),
    );
    setArtifactsOk();
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/app/tasks/t1/review"]}>
        <Routes>
          <Route path="/app/tasks/:taskId/review" element={<ReviewPage />} />
          <Route path="/app/tasks/:taskId" element={<TaskLocation />} />
        </Routes>
      </MemoryRouter>,
    );
    await waitFor(() => expect(getReviewSummary).toHaveBeenCalledWith("r2", expect.any(AbortSignal)));
    const back = await screen.findByRole("button", { name: "返回任务" });
    await user.click(back);
    expect(await screen.findByText("task-location:?run=r2")).toBeInTheDocument();
  });

  it("uses the explicit ?run= parameter", async () => {
    vi.mocked(getTask).mockResolvedValue(
      taskResponse({ id: "t1" }, [
        { id: "r1", status: "succeeded", finished_at: "2026-01-01T00:10:00Z" },
        { id: "r2", status: "failed", finished_at: "2026-01-01T00:20:00Z" },
      ]),
    );
    vi.mocked(getReviewSummary).mockResolvedValue(reviewSummary({ run_id: "r1" }));
    setArtifactsOk();
    render(
      <MemoryRouter initialEntries={["/app/tasks/t1/review?run=r1"]}>
        <Routes>
          <Route path="/app/tasks/:taskId/review" element={<ReviewPage />} />
        </Routes>
      </MemoryRouter>,
    );
    await waitFor(() => expect(getReviewSummary).toHaveBeenCalledWith("r1", expect.any(AbortSignal)));
  });

  it("warns and falls back when the explicit ?run= is missing", async () => {
    vi.mocked(getTask).mockResolvedValue(
      taskResponse({ id: "t1" }, [
        { id: "r1", status: "succeeded", finished_at: "2026-01-01T00:10:00Z" },
      ]),
    );
    vi.mocked(getReviewSummary).mockResolvedValue(reviewSummary({ run_id: "r1" }));
    setArtifactsOk();
    render(
      <MemoryRouter initialEntries={["/app/tasks/t1/review?run=missing"]}>
        <Routes>
          <Route path="/app/tasks/:taskId/review" element={<ReviewPage />} />
        </Routes>
      </MemoryRouter>,
    );
    await waitFor(() =>
      expect(getReviewSummary).toHaveBeenCalledWith("r1", expect.any(AbortSignal)),
    );
    expect(await screen.findByText(/指定的运行记录不存在/)).toBeInTheDocument();
  });
});
