import { describe, expect, it } from "vitest";

import type { Run, RunStatus } from "../../src/api/types";
import { availableRunActions } from "../../src/lib/runActions";

function run(status: RunStatus, overrides: Partial<Run> = {}): Run {
  return {
    id: "r1",
    taskId: "t1",
    attempt: 1,
    status,
    stopReason: null,
    errorCode: null,
    errorMessage: null,
    pauseRequested: false,
    confirmation: null,
    plan: null,
    usage: null,
    sourceUnchanged: null,
    createdAt: null,
    startedAt: null,
    finishedAt: null,
    ...overrides,
  };
}

describe("availableRunActions", () => {
  it("returns all false for no run", () => {
    expect(availableRunActions(null)).toEqual({
      canConfirm: false,
      canCancel: false,
      canResume: false,
      canPause: false,
      isFailed: false,
    });
  });

  it("allows resuming and cancelling paused, interrupted and queued runs", () => {
    for (const status of ["paused", "interrupted", "queued"] as const) {
      const actions = availableRunActions(run(status));
      expect(actions.canResume, status).toBe(true);
      expect(actions.canCancel, status).toBe(true);
    }
  });

  it("allows pausing running runs until a pause is requested", () => {
    expect(availableRunActions(run("running")).canPause).toBe(true);
    expect(availableRunActions(run("running")).canCancel).toBe(true);
    expect(availableRunActions(run("running", { pauseRequested: true })).canPause).toBe(false);
  });

  it("allows confirming only awaiting_confirmation runs with a plan", () => {
    const plan = { summary: "s", steps: [{ title: "a", detail: "" }], files: [], validation: "v", risks: [] };
    expect(availableRunActions(run("awaiting_confirmation")).canConfirm).toBe(false);
    expect(availableRunActions(run("awaiting_confirmation", { plan })).canConfirm).toBe(true);
    expect(availableRunActions(run("awaiting_confirmation", { plan, confirmation: "approved" })).canConfirm).toBe(false);
  });

  it("does not allow actions on terminal runs and marks failed", () => {
    for (const status of ["succeeded", "failed", "cancelled"] as const) {
      const actions = availableRunActions(run(status));
      expect(actions.canResume, status).toBe(false);
      expect(actions.canCancel, status).toBe(false);
      expect(actions.canPause, status).toBe(false);
      expect(actions.canConfirm, status).toBe(false);
    }
    expect(availableRunActions(run("failed")).isFailed).toBe(true);
  });
});
