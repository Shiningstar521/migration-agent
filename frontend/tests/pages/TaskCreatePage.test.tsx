import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useParams } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import {
  createDraft,
  deleteDraft,
  getModelSettings,
  getTask,
  updateDraft,
} from "../../src/api/endpoints";
import { TaskCreatePage } from "../../src/pages/TaskCreatePage";
import { ModelSettingsProvider, useModelSettings } from "../../src/providers/ModelSettingsProvider";
import { DEFAULT_BUDGET, modelSettingsResponse, taskModel, taskResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getTask: vi.fn(),
  createDraft: vi.fn(),
  updateDraft: vi.fn(),
  deleteDraft: vi.fn(),
  getModelSettings: vi.fn(),
}));

function Destination() {
  const { taskId } = useParams();
  const location = useLocation();
  const notice = (location.state as { editBlockedNotice?: string } | null)?.editBlockedNotice;
  return (
    <div>
      task:{taskId}
      {notice ? <span>{notice}</span> : null}
    </div>
  );
}

function ApplyProbe() {
  const { apply } = useModelSettings();
  return (
    <button type="button" onClick={() => apply(modelSettingsResponse())}>
      apply-model
    </button>
  );
}

function renderCreate(initialEntry: string, withProbe = false) {
  return render(
    <ModelSettingsProvider>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/app/tasks/new" element={<TaskCreatePage />} />
          <Route path="/app/tasks/:taskId/edit" element={<TaskCreatePage />} />
          <Route path="/app/tasks/:taskId" element={<Destination />} />
          <Route path="/app/settings/model" element={<div>模型设置页</div>} />
          <Route path="/app" element={<div>工作区首页</div>} />
        </Routes>
      </MemoryRouter>
      {withProbe ? <ApplyProbe /> : null}
    </ModelSettingsProvider>,
  );
}

const budgetTask = taskResponse(
  {
    id: "t-budget",
    title: "报表模块 · 预算耗尽",
    source_path: "/home/demo/projects/report-service",
    acceptance_path: "/home/demo/contracts/report_contract.py",
    budget: {
      ...DEFAULT_BUDGET,
      max_model_calls: 12,
      max_tokens: 200_000,
      max_seconds: 600,
    },
  },
  [{ status: "failed", stop_reason: "model_call_limit", error_code: "budget_exhausted" }],
);

describe("TaskCreatePage", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  describe("budget retry prefill", () => {
    beforeEach(() => {
      vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
      vi.mocked(getTask).mockResolvedValue(budgetTask);
    });

    it("applies the retry adjustment, expands advanced fields, highlights the field and shows an info alert", async () => {
      renderCreate("/app/tasks/new?from=t-budget&retryReason=model_call_limit");
      expect(
        await screen.findByText("已将「模型调用上限」从 12 提高到 18，可继续手动调整后提交。"),
      ).toBeInTheDocument();
      const modelCalls = screen.getByLabelText("模型调用上限") as HTMLInputElement;
      expect(modelCalls.value).toBe("18");
      expect(modelCalls.closest("label")).toHaveAttribute("data-highlighted", "true");
      expect((screen.getByLabelText(/任务标题/) as HTMLInputElement).value).toBe(
        "报表模块 · 预算耗尽 · 重试",
      );
    });

    it("adjusts token_limit to the next multiple of 1000", async () => {
      renderCreate("/app/tasks/new?from=t-budget&retryReason=token_limit");
      expect(
        await screen.findByText("已将「Token 上限」从 200000 提高到 300000，可继续手动调整后提交。"),
      ).toBeInTheDocument();
      expect((screen.getByLabelText("Token 上限") as HTMLInputElement).value).toBe("300000");
    });

    it("shows a warning and does not adjust when the stop reason is unknown", async () => {
      renderCreate("/app/tasks/new?from=t-budget&retryReason=repair_limit");
      const alert = await screen.findByText(/未自动调整/);
      expect(alert).toBeInTheDocument();
      expect(screen.queryByLabelText("模型调用上限")).not.toBeInTheDocument();
    });

    it("keeps other prefilled task fields while adjusting the budget", async () => {
      renderCreate("/app/tasks/new?from=t-budget&retryReason=time_limit");
      expect(await screen.findByText(/已将「时间上限（秒）」从 600 提高到 900/)).toBeInTheDocument();
      expect((screen.getByLabelText(/^来源仓库路径/) as HTMLInputElement).value).toBe(
        "/home/demo/projects/report-service",
      );
      expect((screen.getByLabelText(/^验收契约路径/) as HTMLInputElement).value).toBe(
        "/home/demo/contracts/report_contract.py",
      );
      expect((screen.getByLabelText("时间上限（秒）") as HTMLInputElement).value).toBe("900");
    });

    it("keeps advanced fields collapsed and shows no retry alert without retryReason", async () => {
      renderCreate("/app/tasks/new?from=t-budget");
      await screen.findByDisplayValue("报表模块 · 预算耗尽 · 重试");
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      expect(screen.queryByLabelText("模型调用上限")).not.toBeInTheDocument();
    });
  });

  it("shows the red model banner, disables create, and clears once settings are applied", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({ configured: false, source: "none", apiKeyHint: "" }),
    );
    const user = userEvent.setup();
    renderCreate("/app/tasks/new", true);
    expect(await screen.findByText("尚未配置模型，请先完成模型设置后再创建任务。")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /创建任务/ })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "apply-model" }));
    expect(screen.queryByText("尚未配置模型，请先完成模型设置后再创建任务。")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /创建任务/ })).toBeEnabled();

  });

  it("distinguishes model settings load failure from unconfigured and retries", async () => {
    vi.mocked(getModelSettings)
      .mockRejectedValueOnce(new Error("settings unavailable"))
      .mockResolvedValueOnce(modelSettingsResponse());
    const user = userEvent.setup();
    renderCreate("/app/tasks/new");
    expect(
      await screen.findByText("模型配置加载失败，暂时无法确认模型是否已配置，请重试或前往模型设置。"),
    ).toBeInTheDocument();
    expect(screen.queryByText("尚未配置模型，请先完成模型设置后再创建任务。")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /创建任务/ })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "重试" }));
    await waitFor(() =>
      expect(
        screen.queryByText("模型配置加载失败，暂时无法确认模型是否已配置，请重试或前往模型设置。"),
      ).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: /创建任务/ })).toBeEnabled();
  });

  it("allows saving an editable draft while unconfigured and redirects non-editable drafts", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({ configured: false, source: "none", apiKeyHint: "" }),
    );
    vi.mocked(getTask).mockResolvedValue(taskResponse({ id: "t-edit", status: "pending" }, []));
    vi.mocked(updateDraft).mockResolvedValue(taskModel({ id: "t-edit" }));
    const user = userEvent.setup();
    renderCreate("/app/tasks/t-edit/edit");
    expect(await screen.findByText("编辑草稿任务")).toBeInTheDocument();
    expect(
      screen.getByText("尚未配置模型，保存草稿后仍需完成模型设置才能开始任务。"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "保存修改" })).toBeEnabled();

    const title = screen.getByLabelText(/任务标题/);
    await user.clear(title);
    await user.type(title, "修改后的标题");
    await user.click(screen.getByRole("button", { name: "保存修改" }));
    await waitFor(() => expect(updateDraft).toHaveBeenCalledTimes(1));
    expect(vi.mocked(updateDraft).mock.calls[0][0]).toBe("t-edit");
    expect(vi.mocked(updateDraft).mock.calls[0][1]).toMatchObject({ title: "修改后的标题" });
    expect(await screen.findByText("task:t-edit")).toBeInTheDocument();
  });

  it("redirects non-editable drafts to the task page with an inline notice", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(getTask).mockResolvedValue(
      taskResponse({ id: "t-started", status: "running" }, [{ status: "running" }]),
    );
    renderCreate("/app/tasks/t-started/edit");
    expect(await screen.findByText("该任务已开始或已完成，无法编辑")).toBeInTheDocument();
    expect(screen.getByText("task:t-started")).toBeInTheDocument();
  });

  it("creates a draft with snake_case payload and navigates to the task", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(createDraft).mockResolvedValue(taskModel({ id: "new-id" }));
    const user = userEvent.setup();
    renderCreate("/app/tasks/new");
    await screen.findByLabelText(/任务标题/);
    await user.type(screen.getByLabelText(/任务标题/), "迁移 demo");
    await user.type(screen.getByLabelText(/任务说明/), "请迁移模型");
    await user.type(screen.getByLabelText(/^来源仓库路径/), "/repo/demo");
    await user.type(screen.getByLabelText(/^验收契约路径/), "/repo/contract.py");
    await user.type(screen.getByLabelText(/^目标环境路径/), "/repo/target");
    await user.click(screen.getByRole("button", { name: /创建任务/ }));
    await waitFor(() => expect(createDraft).toHaveBeenCalledTimes(1));
    expect(vi.mocked(createDraft).mock.calls[0][0]).toMatchObject({
      title: "迁移 demo",
      description: "请迁移模型",
      source: "/repo/demo",
      acceptance: "/repo/contract.py",
      workspace_root: "work/agent-tasks",
      validation_mode: "host",
      target_project: "/repo/target",
      max_context_files: 12,
      max_context_bytes: 40000,
      budget: DEFAULT_BUDGET,
    });
    expect(await screen.findByText("task:new-id")).toBeInTheDocument();
  });

  it("requires target_project for host mode and allows blank target in docker mode", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(createDraft).mockResolvedValue(taskModel({ id: "new-docker" }));
    const user = userEvent.setup();
    renderCreate("/app/tasks/new");
    await screen.findByLabelText(/^来源仓库路径/);
    await user.type(screen.getByLabelText(/^来源仓库路径/), "/repo/demo");
    await user.type(screen.getByLabelText(/^验收契约路径/), "/repo/contract.py");
    await user.click(screen.getByRole("button", { name: /创建任务/ }));
    expect(await screen.findByText("host 模式需填写目标环境路径")).toBeInTheDocument();
    expect(createDraft).not.toHaveBeenCalled();

    await user.selectOptions(screen.getByLabelText(/验证模式/), "docker");
    expect(screen.getByText("目标环境路径（可选）")).toBeInTheDocument();
    expect(screen.queryByText("host 模式需填写目标环境路径")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /创建任务/ }));
    await waitFor(() => expect(createDraft).toHaveBeenCalledTimes(1));
    expect(vi.mocked(createDraft).mock.calls[0][0]).toMatchObject({
      validation_mode: "docker",
      target_project: null,
    });
  });

  it("retains input and shows a 422 error alert", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(createDraft).mockRejectedValue(
      new ApiClientError(422, "invalid_request", "source directory does not exist"),
    );
    const user = userEvent.setup();
    renderCreate("/app/tasks/new");
    await screen.findByLabelText(/^来源仓库路径/);
    await user.type(screen.getByLabelText(/^来源仓库路径/), "/missing/repo");
    await user.type(screen.getByLabelText(/^验收契约路径/), "/repo/contract.py");
    await user.type(screen.getByLabelText(/^目标环境路径/), "/repo/target");
    await user.click(screen.getByRole("button", { name: /创建任务/ }));
    expect(await screen.findByText("source directory does not exist")).toBeInTheDocument();
    expect((screen.getByLabelText(/^来源仓库路径/) as HTMLInputElement).value).toBe("/missing/repo");
  });

  it("blocks invalid numeric fields before calling the API", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const user = userEvent.setup();
    renderCreate("/app/tasks/new");
    await screen.findByLabelText(/^来源仓库路径/);
    await user.type(screen.getByLabelText(/^来源仓库路径/), "/repo/demo");
    await user.type(screen.getByLabelText(/^验收契约路径/), "/repo/contract.py");
    await user.type(screen.getByLabelText(/^目标环境路径/), "/repo/target");
    await user.click(screen.getByRole("button", { name: /高级配置/ }));
    const timeoutInput = screen.getByLabelText("超时秒数");
    await user.clear(timeoutInput);
    await user.type(timeoutInput, "99999");
    const filesInput = screen.getByLabelText("上下文文件上限");
    await user.clear(filesInput);
    await user.type(filesInput, "501");
    await user.click(screen.getByRole("button", { name: /创建任务/ }));
    expect(createDraft).not.toHaveBeenCalled();
    expect(await screen.findByText("请修正表单中的错误后再提交。")).toBeInTheDocument();
    expect(screen.getByText("超时秒数需在 1–7200 之间")).toBeInTheDocument();
    expect(screen.getByText("上下文文件上限需为 1–500 的整数")).toBeInTheDocument();
  });

  it("deletes a draft from edit mode after confirmation", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(getTask).mockResolvedValue(taskResponse({ id: "t-del", status: "pending" }, []));
    vi.mocked(deleteDraft).mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderCreate("/app/tasks/t-del/edit");
    await screen.findByText("编辑草稿任务");
    await user.click(screen.getByRole("button", { name: /删除草稿/ }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "删除" }));
    await waitFor(() => expect(deleteDraft).toHaveBeenCalledWith("t-del"));
    expect(await screen.findByText("工作区首页")).toBeInTheDocument();
  });
});
