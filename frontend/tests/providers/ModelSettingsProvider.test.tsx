import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getModelSettings } from "../../src/api/endpoints";
import { ModelSettingsProvider, useModelSettings } from "../../src/providers/ModelSettingsProvider";
import { modelSettingsResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getModelSettings: vi.fn(),
}));

function Probe() {
  const { status, configured, modelName, apply, refresh } = useModelSettings();
  return (
    <div>
      <span data-testid="status">{status}</span>
      <span data-testid="configured">{String(configured)}</span>
      <span data-testid="model">{modelName}</span>
      <button
        type="button"
        onClick={() =>
          apply(
            modelSettingsResponse({
              configured: true,
              source: "settings",
              model: "gpt-4o-mini",
              provider: "openai",
              baseUrl: "https://api.openai.com/v1",
            }),
          )
        }
      >
        apply-openai
      </button>
      <button type="button" onClick={() => void refresh()}>
        manual-refresh
      </button>
    </div>
  );
}

function renderProvider() {
  return render(
    <ModelSettingsProvider>
      <Probe />
    </ModelSettingsProvider>,
  );
}

describe("ModelSettingsProvider", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads settings on mount and exposes configured/modelName", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    renderProvider();
    expect(screen.getByTestId("status")).toHaveTextContent("loading");
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("ready"));
    expect(screen.getByTestId("configured")).toHaveTextContent("true");
    expect(screen.getByTestId("model")).toHaveTextContent("deepseek-flash");
    expect(getModelSettings).toHaveBeenCalledTimes(1);
  });

  it("apply updates global state immediately without an extra request", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("ready"));
    fireEvent.click(screen.getByRole("button", { name: "apply-openai" }));
    expect(screen.getByTestId("model")).toHaveTextContent("gpt-4o-mini");
    expect(getModelSettings).toHaveBeenCalledTimes(1);
  });

  it("throttles focus refresh to at most once per 10 seconds", async () => {
    let now = 1_000;
    vi.spyOn(Date, "now").mockImplementation(() => now);
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("ready"));
    expect(getModelSettings).toHaveBeenCalledTimes(1);

    fireEvent.focus(window);
    await act(async () => {
      await Promise.resolve();
    });
    expect(getModelSettings).toHaveBeenCalledTimes(1);

    now += 10_001;
    vi.mocked(getModelSettings).mockResolvedValue(
      modelSettingsResponse({ model: "deepseek-chat" }),
    );
    fireEvent.focus(window);
    await waitFor(() => expect(getModelSettings).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByTestId("model")).toHaveTextContent("deepseek-chat"));

    vi.mocked(getModelSettings).mockClear();
    fireEvent.click(screen.getByRole("button", { name: "manual-refresh" }));
    await waitFor(() => expect(getModelSettings).toHaveBeenCalledTimes(1));
  });

  it("ignores a stale load response after a newer load resolves", async () => {
    let resolveFirst: ((value: ReturnType<typeof modelSettingsResponse>) => void) | null = null;
    vi.mocked(getModelSettings)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveFirst = resolve;
          }),
      )
      .mockResolvedValueOnce(modelSettingsResponse({ model: "deepseek-chat" }));
    renderProvider();
    fireEvent.click(screen.getByRole("button", { name: "manual-refresh" }));
    await waitFor(() => expect(screen.getByTestId("model")).toHaveTextContent("deepseek-chat"));

    await act(async () => {
      (resolveFirst as ((value: ReturnType<typeof modelSettingsResponse>) => void) | null)?.(
        modelSettingsResponse({ model: "stale-model" }),
      );
      await Promise.resolve();
    });

    expect(screen.getByTestId("model")).toHaveTextContent("deepseek-chat");
    expect(screen.getByTestId("status")).toHaveTextContent("ready");
  });

  it("keeps rendering usable after a failed load and can retry", async () => {
    vi.mocked(getModelSettings)
      .mockRejectedValueOnce(new Error("network down"))
      .mockResolvedValueOnce(modelSettingsResponse());
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("error"));
    expect(screen.getByTestId("configured")).toHaveTextContent("false");
    fireEvent.click(screen.getByRole("button", { name: "manual-refresh" }));
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("ready"));
    expect(screen.getByTestId("configured")).toHaveTextContent("true");
  });
});
