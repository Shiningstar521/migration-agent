import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  getModelSettings,
  getReviewSummary,
  getRun,
  getTask,
  listChatMessages,
  listEvents,
  listRawEvents,
} from "../../src/api/endpoints";
import { useTaskWorkspace } from "../../src/hooks/useTaskWorkspace";
import { modelSettingsResponse, reviewSummary, taskResponse } from "../helpers/fixtures";

vi.mock("../../src/api/endpoints", () => ({
  getModelSettings: vi.fn(),
  getReviewSummary: vi.fn(),
  getRun: vi.fn(),
  getTask: vi.fn(),
  listChatMessages: vi.fn(),
  listEvents: vi.fn(),
  listRawEvents: vi.fn(),
  startDraft: vi.fn(),
  updateDraft: vi.fn(),
  confirmRun: vi.fn(),
  pauseRun: vi.fn(),
  resumeRun: vi.fn(),
  cancelRun: vi.fn(),
  getPreflight: vi.fn(),
  fetchArtifactText: vi.fn(),
}));

describe("useTaskWorkspace", () => {
  it("clears a previous run-load pageError after a successful reload", async () => {
    vi.mocked(getModelSettings).mockResolvedValue(modelSettingsResponse());
    vi.mocked(listChatMessages).mockResolvedValue({
      messages: [],
      limit: 50,
      before_id: null,
      has_more: false,
    });
    vi.mocked(listEvents).mockResolvedValue([]);
    vi.mocked(listRawEvents).mockResolvedValue([]);
    vi.mocked(getReviewSummary).mockResolvedValue(reviewSummary());
    const data = taskResponse({ id: "t1", status: "queued" }, [{ id: "r1", status: "queued" }]);
    vi.mocked(getTask).mockResolvedValue(data);
    vi.mocked(getRun)
      .mockRejectedValueOnce(new Error("run load failed"))
      .mockResolvedValue(data.runs[0]);

    const { result } = renderHook(() => useTaskWorkspace("t1", "r1"));
    await waitFor(() => expect(result.current.pageError).toBe("run load failed"));
    await act(async () => {
      await result.current.reloadLatest();
    });
    await waitFor(() => expect(result.current.pageError).toBeNull());
    expect(result.current.run?.id).toBe("r1");
  });
});
