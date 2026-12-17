import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../src/api/client";
import {
  deleteModelSettings,
  getModelSettings,
  testModelSettings,
  updateModelSettings,
} from "../../src/api/endpoints";
import { ModelSettingsPage } from "../../src/pages/ModelSettingsPage";
import { ModelSettingsProvider } from "../../src/providers/ModelSettingsProvider";
import { modelSettingsResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getModelSettings: vi.fn(),
  updateModelSettings: vi.fn(),
  deleteModelSettings: vi.fn(),
  testModelSettings: vi.fn(),
}));

function renderPage() {
  return render(
    <ModelSettingsProvider>
      <MemoryRouter>
        <ModelSettingsPage />
      </MemoryRouter>
    </ModelSettingsProvider>,
  );
}

describe("ModelSettingsPage", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows env key mask as **** and toggles API Key visibility", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({ configured: true, source: "env", apiKeyHint: "****" }),
    );
    renderPage();
    expect(await screen.findByText("Key 来自环境变量")).toBeInTheDocument();
    expect(screen.getByText(/当前 Key 来自环境变量（\*\*\*\*）/)).toBeInTheDocument();
    const keyInput = screen.getByLabelText(/^API Key/) as HTMLInputElement;
    expect(keyInput).toHaveAttribute("type", "password");
    expect(keyInput.placeholder).toContain("****");
    fireEvent.click(screen.getByRole("button", { name: "显示 API Key" }));
    expect(keyInput).toHaveAttribute("type", "text");
  });

  it("links provider presets to base URL/model without overwriting the API key", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({
        configured: false,
        source: "none",
        apiKeyHint: "",
      }),
    );
    const user = userEvent.setup();
    renderPage();
    const keyInput = await screen.findByLabelText(/^API Key/);
    await user.type(keyInput, "sk-abc");
    await user.selectOptions(screen.getByLabelText(/^供应商预设/), "openai");
    expect((screen.getByLabelText(/^模型名称/) as HTMLInputElement).value).toBe("gpt-4o-mini");
    expect((screen.getByLabelText(/^Base URL/) as HTMLInputElement).value).toBe(
      "https://api.openai.com/v1",
    );
    expect((keyInput as HTMLInputElement).value).toBe("sk-abc");
  });

  it("validates required fields and Base URL rules", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({ configured: false, source: "none", apiKeyHint: "" }),
    );
    const user = userEvent.setup();
    renderPage();
    await screen.findByLabelText(/^API Key/);
    await user.click(screen.getByRole("button", { name: /保存设置/ }));
    expect(await screen.findByText("首次配置必须填写 API Key")).toBeInTheDocument();
    expect(updateModelSettings).not.toHaveBeenCalled();

    const baseUrl = screen.getByLabelText(/^Base URL/);
    await user.clear(baseUrl);
    await user.type(baseUrl, "http://remote.example.com/v1");
    await user.click(screen.getByRole("button", { name: /测试连接/ }));
    expect(await screen.findByText(/Base URL 必须使用 https/)).toBeInTheDocument();

    await user.clear(baseUrl);
    await user.type(baseUrl, "https://user:pass@example.com/v1");
    await user.click(screen.getByRole("button", { name: /测试连接/ }));
    expect(await screen.findByText("Base URL 不能包含用户名或密码")).toBeInTheDocument();
    expect(testModelSettings).not.toHaveBeenCalled();
  });

  it("saves without api_key when the field is left blank", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(updateModelSettings).mockResolvedValue(
      modelSettingsResponse({ model: "deepseek-flash" }),
    );
    const user = userEvent.setup();
    renderPage();
    await screen.findByLabelText(/^API Key/);
    await user.click(screen.getByRole("button", { name: /保存设置/ }));
    await waitFor(() => expect(updateModelSettings).toHaveBeenCalledTimes(1));
    const payload = vi.mocked(updateModelSettings).mock.calls[0][0];
    expect(payload).not.toHaveProperty("api_key");
    expect(payload).toMatchObject({
      provider: "deepseek",
      base_url: "https://api.deepseek.com",
      model: "deepseek-flash",
      timeout_seconds: 120,
      max_retries: 3,
    });
    expect(await screen.findByText("已保存，新任务与对话立即生效。")).toBeInTheDocument();
  });

  it("maps each test connection failure reason and success result", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const user = userEvent.setup();
    renderPage();
    await screen.findByLabelText(/^API Key/);
    const cases: [string, string][] = [
      ["invalid_key", "API Key 无效或已过期"],
      ["model_not_found", "模型不存在或无权访问"],
      ["unreachable", "无法连接到 Base URL"],
      ["timeout", "连接超时"],
      ["invalid_url", "Base URL 不合法"],
    ];
    for (const [reason, expected] of cases) {
      vi.mocked(testModelSettings).mockRejectedValueOnce(
        new ApiClientError(400, "model_test_failed", `failed: ${reason}`, { reason }),
      );
      await user.click(screen.getByRole("button", { name: /测试连接/ }));
      expect(await screen.findByText(expected)).toBeInTheDocument();
    }
    vi.mocked(testModelSettings).mockResolvedValueOnce({
      ok: true,
      model: "deepseek-flash",
      latency_ms: 218,
    });
    await user.click(screen.getByRole("button", { name: /测试连接/ }));
    expect(await screen.findByText(/连接成功 · deepseek-flash · 延迟 218 ms/)).toBeInTheDocument();
  });

  it("shows field error for server 422 responses", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(updateModelSettings).mockRejectedValue(
      new ApiClientError(422, "invalid_request", "base_url is invalid"),
    );
    const user = userEvent.setup();
    renderPage();
    await screen.findByLabelText(/^API Key/);
    await user.click(screen.getByRole("button", { name: /保存设置/ }));
    expect(await screen.findByText("Base URL 不合法，请检查格式")).toBeInTheDocument();
  });

  it("clears settings after confirmation and falls back to unconfigured", async () => {
    vi.mocked(getModelSettings)
      .mockResolvedValueOnce(modelSettingsResponse())
      .mockResolvedValueOnce(
        modelSettingsResponse({
          configured: false,
          source: "none",
          apiKeyHint: "",
          model: "deepseek-flash",
        }),
      );
    vi.mocked(deleteModelSettings).mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderPage();
    await screen.findByLabelText(/^API Key/);
    expect(screen.getByText(/API Key 以明文保存在本机数据库/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /清除设置/ }));
    await user.click(screen.getByRole("button", { name: "确认清除" }));
    await waitFor(() => expect(deleteModelSettings).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("未配置")).toBeInTheDocument();
  });

  it("syncs form fields when settings change externally (focus refresh)", async () => {
    let now = 5_000;
    vi.spyOn(Date, "now").mockImplementation(() => now);
    vi.mocked(getModelSettings)
      .mockResolvedValueOnce(modelSettingsResponse())
      .mockResolvedValueOnce(modelSettingsResponse({ model: "deepseek-chat" }));
    const user = userEvent.setup();
    renderPage();
    const modelInput = await screen.findByLabelText(/^模型名称/);
    expect(modelInput).toHaveValue("deepseek-flash");
    now += 10_001;
    fireEvent.focus(window);
    await waitFor(() => expect(modelInput).toHaveValue("deepseek-chat"));
    expect(user).toBeTruthy();
    vi.restoreAllMocks();
  });

  it("shows a retry action when loading settings fails", async () => {
    vi.mocked(getModelSettings)
      .mockRejectedValueOnce(new Error("network down"))
      .mockResolvedValueOnce(modelSettingsResponse());
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("network down")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "重试" }));
    expect(await screen.findByLabelText(/^API Key/)).toBeInTheDocument();
  });

  it("returns to the originating task page, not the workspace root", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const user = userEvent.setup();
    let path = "";
    const Probe = () => {
      path = useLocation().pathname;
      return null;
    };
    render(
      <ModelSettingsProvider>
        <MemoryRouter initialEntries={["/app/tasks/task-1", "/app/settings/model"]}>
          <Probe />
          <Routes>
            <Route path="/app/tasks/:taskId" element={<div>任务工作页</div>} />
            <Route path="/app/settings/model" element={<ModelSettingsPage />} />
          </Routes>
        </MemoryRouter>
      </ModelSettingsProvider>,
    );
    await screen.findByLabelText(/^API Key/);
    expect(path).toBe("/app/settings/model");
    await user.click(screen.getByRole("button", { name: "返回工作区" }));
    expect(path).toBe("/app/tasks/task-1");
  });

  it("falls back to the workspace root on direct navigation", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    const user = userEvent.setup();
    let path = "";
    const Probe = () => {
      path = useLocation().pathname;
      return null;
    };
    render(
      <ModelSettingsProvider>
        <MemoryRouter initialEntries={["/app/settings/model"]}>
          <Probe />
          <Routes>
            <Route path="/app" element={<div>工作区首页</div>} />
            <Route path="/app/settings/model" element={<ModelSettingsPage />} />
          </Routes>
        </MemoryRouter>
      </ModelSettingsProvider>,
    );
    await screen.findByLabelText(/^API Key/);
    await user.click(screen.getByRole("button", { name: "返回工作区" }));
    expect(path).toBe("/app");
  });
});
