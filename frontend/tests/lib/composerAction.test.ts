import { describe, expect, it } from "vitest";

import type { Run, RunStatus } from "../../src/api/types";
import { composerAction } from "../../src/lib/composerAction";

function baseRun(status: RunStatus, overrides: Partial<Run> = {}): Run {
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

describe("composerAction", () => {
  it("starts a pending draft", () => {
    expect(composerAction(null, { status: "pending" })).toMatchObject({
      id: "start",
      label: "开始任务",
      kind: "start",
      disabled: false,
    });
  });

  it("shows queued and pausing as disabled loading states", () => {
    expect(composerAction(baseRun("queued"), { status: "queued" })).toMatchObject({
      id: "queued",
      label: "排队中",
      disabled: true,
      loading: true,
    });
    expect(
      composerAction(baseRun("running", { pauseRequested: true }), { status: "running" }),
    ).toMatchObject({ id: "pausing", label: "暂停中…", disabled: true, loading: true });
  });

  it("pauses running runs", () => {
    expect(composerAction(baseRun("running"), { status: "running" })).toMatchObject({
      id: "pause",
      label: "暂停任务",
      kind: "pause",
      disabled: false,
    });
  });

  it("resumes paused and interrupted runs via resume", () => {
    const paused = composerAction(baseRun("paused"), { status: "paused" });
    expect(paused).toMatchObject({ id: "resume_paused", label: "继续任务", kind: "resume" });
    const interrupted = composerAction(baseRun("interrupted"), { status: "interrupted" });
    expect(interrupted).toMatchObject({
      id: "resume_interrupted",
      label: "恢复任务",
      kind: "resume",
    });
  });

  it("waits for confirmation while awaiting_confirmation", () => {
    expect(composerAction(baseRun("awaiting_confirmation"), { status: "awaiting_confirmation" })).toMatchObject({
      id: "awaiting",
      label: "待确认计划",
      disabled: true,
    });
  });

  it("offers new task on terminal states and budget retry on budget exhaustion", () => {
    expect(composerAction(baseRun("succeeded"), { status: "succeeded" })).toMatchObject({
      id: "new",
      label: "新建任务",
      kind: "new",
    });
    expect(composerAction(baseRun("cancelled"), { status: "cancelled" }).kind).toBe("new");
    expect(
      composerAction(baseRun("failed", { errorCode: "budget_exhausted" }), { status: "failed" }),
    ).toMatchObject({ id: "new_retry", label: "新建任务", kind: "new" });
    expect(
      composerAction(baseRun("failed", { errorCode: "internal_error" }), { status: "failed" }),
    ).toMatchObject({ id: "new" });
  });
});
