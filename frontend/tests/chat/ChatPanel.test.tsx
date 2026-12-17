import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getModelSettings, updateModelSettings } from "../../src/api/endpoints";
import type { ChatMessage, Run } from "../../src/api/types";
import { ChatPanel, type ChatPanelProps } from "../../src/components/chat/ChatPanel";
import { ModelSettingsProvider } from "../../src/providers/ModelSettingsProvider";
import { modelSettingsResponse, SAMPLE_PLAN, taskResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getModelSettings: vi.fn(),
  updateModelSettings: vi.fn(),
}));

const task = taskResponse().task;

function runWith(status: Run["status"], overrides: Partial<Run> = {}): Run {
  return { ...taskResponse({}, [{ status }]).runs[0], ...overrides };
}

function props(overrides: Partial<ChatPanelProps> = {}): ChatPanelProps {
  return {
    task,
    run: null,
    messages: [],
    messagesLoading: false,
    messagesHasMore: false,
    loadingEarlier: false,
    onLoadEarlier: vi.fn(),
    streaming: false,
    chatError: null,
    onSend: vi.fn(async () => true),
    onStop: vi.fn(),
    review: null,
    busy: false,
    actionError: null,
    onOpenSettings: vi.fn(),
    onApprove: vi.fn(),
    onReject: vi.fn(),
    onPause: vi.fn(),
    onResume: vi.fn(),
    onCancel: vi.fn(),
    onBudgetTopup: vi.fn(),
    onRedeliver: vi.fn(),
    onStart: vi.fn(async () => true),
    onOpenReview: vi.fn(),
    onExport: vi.fn(),
    runMissing: false,
    ...overrides,
  };
}

function renderChat(panelProps: ChatPanelProps) {
  return render(
    <ModelSettingsProvider>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<ChatPanel {...panelProps} />} />
          <Route path="/app/settings/model" element={<div>模型设置页</div>} />
        </Routes>
      </MemoryRouter>
    </ModelSettingsProvider>,
  );
}

describe("ChatPanel", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("allows consulting the agent in draft and still starts with the input as description", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const onStart = vi.fn(async () => true);
    const onSend = vi.fn(async () => true);
    const user = userEvent.setup();
    renderChat(props({ onStart, onSend }));
    expect(screen.getByText("这个任务要做什么？")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "当前模型与切换" })).toHaveTextContent(
        "deepseek-flash",
      ),
    );
    const send = screen.getByRole("button", { name: "发送消息" });
    expect(send).toHaveAttribute("title", "向 Agent 咨询这个迁移任务（Enter）");

    const input = screen.getByPlaceholderText(/向 Agent 咨询这个迁移/);
    await user.type(input, "这个仓库要怎么迁移？");
    await user.click(send);
    expect(onSend).toHaveBeenCalledWith("这个仓库要怎么迁移？");
    await waitFor(() => expect((input as HTMLTextAreaElement).value).toBe(""));

    await user.type(input, "补充说明内容");
    await user.click(screen.getByRole("button", { name: /开始任务/ }));
    expect(onStart).toHaveBeenCalledWith("补充说明内容");
    await waitFor(() => expect((input as HTMLTextAreaElement).value).toBe(""));
  });

  it("sends chat messages on Enter and exposes a stop button while streaming", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const onSend = vi.fn(async () => true);
    const onStop = vi.fn();
    const user = userEvent.setup();
    const panelProps = props({ run: runWith("running"), onSend, onStop });
    const { rerender } = renderChat(panelProps);
    const input = await screen.findByPlaceholderText(/问问 Agent/);
    await user.type(input, "现在执行到哪个阶段了？{Enter}");
    await waitFor(() => expect(onSend).toHaveBeenCalledWith("现在执行到哪个阶段了？"));
    await waitFor(() => expect((input as HTMLTextAreaElement).value).toBe(""));

    rerender(
      <ModelSettingsProvider>
        <MemoryRouter>
          <Routes>
            <Route path="/" element={<ChatPanel {...panelProps} streaming />} />
          </Routes>
        </MemoryRouter>
      </ModelSettingsProvider>,
    );
    const stop = await screen.findByRole("button", { name: "停止生成" });
    await user.click(stop);
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "发送消息" })).not.toBeInTheDocument();
  });

  it("does not send on Enter while an IME composition is active", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const onSend = vi.fn(async () => true);
    renderChat(props({ run: runWith("running"), onSend }));
    const input = await screen.findByPlaceholderText(/问问 Agent/);
    fireEvent.change(input, { target: { value: "迁移计划" } });

    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(onSend).not.toHaveBeenCalled();

    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(onSend).toHaveBeenCalledWith("迁移计划"));
  });

  it("renders markdown code blocks and inline alerts including the model settings shortcut", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const onOpenSettings = vi.fn();
    const messages: ChatMessage[] = [
      {
        id: "server-1",
        serverId: 1,
        role: "assistant",
        content: "迁移 `field_validator`：\n\n```python\nclass User: pass\n```",
        createdAt: "2026-01-01T00:00:00Z",
      },
    ];
    const user = userEvent.setup();
    renderChat(
      props({
        run: runWith("paused"),
        messages,
        chatError: "对话模型请求失败",
        actionError: { code: "model_not_configured", message: "模型未配置，请先完成模型设置" },
        onOpenSettings,
      }),
    );
    expect(await screen.findByText("对话模型请求失败")).toBeInTheDocument();
    expect(screen.getByText("模型未配置，请先完成模型设置")).toBeInTheDocument();
    expect(screen.getByText("class User: pass")).toBeInTheDocument();
    expect(screen.getByText("field_validator")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /去设置模型/ }));
    expect(onOpenSettings).toHaveBeenCalledTimes(1);
  });

  it("shows the task model override and quick-switches with full provider/base_url", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(updateModelSettings).mockResolvedValue(
      modelSettingsResponse({
        provider: "openai",
        model: "gpt-4o-mini",
        baseUrl: "https://api.openai.com/v1",
      }),
    );
    const user = userEvent.setup();
    renderChat(props({ run: runWith("running"), task: { ...task, modelName: "deepseek-chat" } }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "当前模型与切换" })).toHaveTextContent(
        "deepseek-chat",
      ),
    );
    await user.click(screen.getByRole("button", { name: "当前模型与切换" }));
    await user.click(await screen.findByRole("menuitem", { name: /gpt-4o-mini/ }));
    await waitFor(() => expect(updateModelSettings).toHaveBeenCalledTimes(1));
    expect(vi.mocked(updateModelSettings).mock.calls[0][0]).toEqual({
      provider: "openai",
      model: "gpt-4o-mini",
      base_url: "https://api.openai.com/v1",
    });
    // Task-level override still takes precedence for the effective badge label.
    expect(screen.getByRole("button", { name: "当前模型与切换" })).toHaveTextContent("deepseek-chat");
  });

  it("navigates to model settings when unconfigured", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({ configured: false, source: "none", apiKeyHint: "" }),
    );
    const user = userEvent.setup();
    renderChat(props({ run: runWith("paused") }));
    const badge = await screen.findByRole("button", { name: "当前模型与切换" });
    expect(badge).toHaveTextContent("未配置模型");
    expect(screen.getByRole("button", { name: "发送消息" })).toBeDisabled();
    await user.click(badge);
    expect(await screen.findByText("模型设置页")).toBeInTheDocument();
  });

  it("renders plan actions and focuses composer from the budget failure card", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const onApprove = vi.fn();
    const onReject = vi.fn();
    const user = userEvent.setup();
    const { unmount } = renderChat(
      props({
        run: runWith("awaiting_confirmation", { plan: {
          summary: SAMPLE_PLAN.summary,
          steps: SAMPLE_PLAN.steps.map((title) => ({ title, detail: "" })),
          files: SAMPLE_PLAN.files,
          validation: SAMPLE_PLAN.validation,
          risks: [],
        } }),
        onApprove,
        onReject,
      }),
    );
    await user.click(screen.getByRole("button", { name: "批准并执行" }));
    expect(onApprove).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "拒绝计划" }));
    expect(onReject).toHaveBeenCalledTimes(1);
    unmount();

    renderChat(
      props({
        run: runWith("failed", {
          errorCode: "budget_exhausted",
          stopReason: "model_call_limit",
          errorMessage: "预算耗尽",
        }),
      }),
    );
    await user.click(await screen.findByRole("button", { name: /问问 Agent/ }));
    expect(document.getElementById("chat-composer-input")).toHaveFocus();
  });
});
