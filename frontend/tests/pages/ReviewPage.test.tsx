import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import { downloadArtifact, getRun, getTask } from "../../src/api/endpoints";
import type { RunDetail, RunListItem, TaskModel, TaskResponse } from "../../src/api/types";
import { ReviewPage } from "../../src/pages/ReviewPage";
import { triggerBlobDownload } from "../../src/utils/download";

vi.mock("../../src/api/endpoints", () => ({
  getTask: vi.fn(),
  getRun: vi.fn(),
  listArtifacts: vi.fn(),
  downloadArtifact: vi.fn(),
}));

vi.mock("../../src/utils/download", () => ({
  triggerBlobDownload: vi.fn(),
}));

vi.mock("@monaco-editor/react", () => ({
  DiffEditor: (props: { original?: string; modified?: string }) => (
    <div data-testid="monaco-diff">
      {`${String(props.original).replace(/\n/g, "\\n")}|${String(props.modified).replace(/\n/g, "\\n")}`}
    </div>
  ),
}));

const mockedGetTask = vi.mocked(getTask);
const mockedGetRun = vi.mocked(getRun);
const mockedDownload = vi.mocked(downloadArtifact);
const mockedTriggerDownload = vi.mocked(triggerBlobDownload);

const PATCH = [
  "--- a/sample_app/models.py",
  "+++ b/sample_app/models.py",
  "@@ -1 +1 @@",
  "-value = 1",
  "+value = 2",
  "--- a/sample_app/service.py",
  "+++ b/sample_app/service.py",
  "@@ -1 +1 @@",
  "-old",
  "+new",
  "",
].join("\n");

function makeRun(): RunDetail {
  return {
    id: "r1",
    task_id: "t1",
    status: "succeeded",
    stop_reason: "validation_passed",
    thread_id: "th1",
    workspace_path: "/work/repo",
    start_checkpoint: null,
    result_checkpoint: null,
    plan: null,
    confirmation: "approved",
    confirmed_at: null,
    usage: null,
    recovery_attempts: 0,
    recovery_not_before: null,
    source_unchanged: true,
    error_code: null,
    error_message: null,
    created_at: "2026-12-15T10:00:00Z",
    started_at: null,
    finished_at: "2026-12-15T10:05:00Z",
  };
}

function makeTaskResponse(run: RunDetail): TaskResponse {
  const task: TaskModel = {
    id: "t1",
    status: "succeeded",
    source_path: "/repo",
    source_commit: null,
    acceptance_path: "/contract.py",
    target_project: "/target",
    validation_mode: "host",
    image: "migration-agent-runner:py312",
    workspace_root: "/work",
    scope_include: [],
    scope_exclude: [],
    core_files: [],
    budget: {},
    run_config: {},
    created_at: null,
    updated_at: null,
  };
  const runItem: RunListItem = { ...run, attempt: 1 };
  return { task, runs: [runItem] };
}

function mockStatus(run: RunDetail, kinds: string[]) {
  return {
    run,
    task: { id: "t1", status: run.status, source_path: "/repo", acceptance_path: "/contract.py" },
    events: [],
    artifacts: kinds.map((kind) => ({
      kind,
      relative_path: `artifacts/${kind}`,
      sha256: "a".repeat(64),
      byte_count: 128,
    })),
    preflight: null,
  };
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/tasks/t1/review?run=r1"]}>
      <Routes>
        <Route path="/tasks/:taskId/review" element={<ReviewPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

function snapshotBlob() {
  const encode = (value: string) => Buffer.from(value).toString("base64");
  return new Blob([
    JSON.stringify({
      schema_version: 1,
      files: { "sample_app/models.py": "hash", "sample_app/service.py": "hash" },
      contents: {
        "sample_app/models.py": encode("value = 1\n"),
        "sample_app/service.py": encode("old\n"),
      },
    }),
  ]);
}

function setupArtifacts() {
  const run = makeRun();
  mockedGetTask.mockResolvedValue(makeTaskResponse(run));
  mockedGetRun.mockResolvedValue(mockStatus(run, ["diff", "result", "initial_snapshot"]));
  mockedDownload.mockImplementation(async (_runId, kind) => {
    if (kind === "diff") return new Blob([PATCH]);
    if (kind === "result") {
      return new Blob([
        JSON.stringify({
          status: "success",
          validation: { passed: true, returncode: 0, stdout: "10 passed" },
          changed_files: ["sample_app/models.py", "sample_app/service.py"],
        }),
      ]);
    }
    if (kind === "initial_snapshot") return snapshotBlob();
    throw new ApiClientError(404, "not_found", `artifact not found: ${kind}`);
  });
}

describe("ReviewPage", () => {
  beforeEach(() => {
    mockedGetTask.mockReset();
    mockedGetRun.mockReset();
    mockedDownload.mockReset();
    mockedTriggerDownload.mockReset();
  });

  it("shows files, switches diff sides, validation and exports the patch", async () => {
    setupArtifacts();
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText("sample_app/models.py")).toBeInTheDocument();
    expect(await screen.findByText("通过")).toBeInTheDocument();
    expect(screen.getByTestId("monaco-diff")).toHaveTextContent("value = 1\\n|value = 2\\n");

    await user.click(screen.getByRole("button", { name: "sample_app/service.py" }));
    expect(screen.getByTestId("monaco-diff")).toHaveTextContent("old\\n|new\\n");

    await user.click(screen.getByRole("button", { name: "导出补丁" }));
    await waitFor(() => {
      expect(mockedDownload).toHaveBeenCalledWith("r1", "diff");
      expect(mockedTriggerDownload).toHaveBeenCalledWith(expect.anything(), "agent.diff");
    });
  });

  it("shows an empty state when diff artifact returns 404", async () => {
    const run = makeRun();
    mockedGetTask.mockResolvedValue(makeTaskResponse(run));
    mockedGetRun.mockResolvedValue(mockStatus(run, ["diff", "result"]));
    mockedDownload.mockImplementation(async (_runId, kind) => {
      if (kind === "result") {
        return new Blob([JSON.stringify({ validation: { passed: true } })]);
      }
      throw new ApiClientError(404, "not_found", "artifact not found");
    });
    renderPage();

    expect(await screen.findByText("尚无可用代码差异")).toBeInTheDocument();
  });

  it("still renders a fallback when initial snapshot is missing", async () => {
    const run = makeRun();
    mockedGetTask.mockResolvedValue(makeTaskResponse(run));
    mockedGetRun.mockResolvedValue(mockStatus(run, ["diff", "result"]));
    mockedDownload.mockImplementation(async (_runId, kind) => {
      if (kind === "diff") {
        return new Blob([
          "--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+created = True\n",
        ]);
      }
      if (kind === "result") {
        return new Blob([JSON.stringify({ validation: { passed: true }, changed_files: ["new.py"] })]);
      }
      throw new ApiClientError(404, "not_found", "missing snapshot");
    });
    renderPage();

    expect(await screen.findByText(/未找到初始快照/)).toBeInTheDocument();
    expect(await screen.findByText("new.py")).toBeInTheDocument();
    expect(screen.getByTestId("monaco-diff")).toHaveTextContent("|created = True\\n");
  });
});
