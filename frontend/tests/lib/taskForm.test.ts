import { describe, expect, it } from "vitest";

import type { Task } from "../../src/api/types";
import {
  DEFAULT_BUDGET,
  draftPayloadFromForm,
  emptyTaskForm,
  taskFormFromTask,
  validateTaskFormNumbers,
} from "../../src/lib/taskForm";

const task: Task = {
  id: "t1",
  title: "demo",
  description: "迁移说明",
  status: "pending",
  updatedAt: "2026-01-01T00:00:00Z",
  source: "/repo/demo",
  acceptance: "/repo/contract.py",
  workspaceRoot: "/work/tasks",
  validationMode: "host",
  targetProject: "/repo/target",
  modelName: "deepseek-flash",
  image: "migration-agent-runner:py312",
  timeoutSeconds: 300,
  maxContextFiles: 12,
  maxContextBytes: 40_000,
  sourceCommit: "abc123",
  scopeInclude: ["src/**"],
  scopeExclude: ["docs/**"],
  coreFiles: ["src/models.py"],
  budget: { ...DEFAULT_BUDGET },
};

describe("taskForm", () => {
  it("maps a task into form values and back into a snake_case payload", () => {
    const form = taskFormFromTask(task);
    expect(form.title).toBe("demo");
    expect(form.description).toBe("迁移说明");
    expect(form.scopeInclude).toBe("src/**");
    expect(form.timeoutSeconds).toBe("300");

    const payload = draftPayloadFromForm(form);
    expect(payload).toMatchObject({
      title: "demo",
      description: "迁移说明",
      source: "/repo/demo",
      acceptance: "/repo/contract.py",
      workspace_root: "/work/tasks",
      validation_mode: "host",
      target_project: "/repo/target",
      model_name: "deepseek-flash",
      source_commit: "abc123",
      scope_include: ["src/**"],
      scope_exclude: ["docs/**"],
      core_files: ["src/models.py"],
      max_context_files: 12,
      max_context_bytes: 40000,
      timeout_seconds: 300,
    });
    expect(payload.budget).toEqual(DEFAULT_BUDGET);
  });

  it("validates numeric bounds mirrored from the backend", () => {
    const form = emptyTaskForm();
    expect(validateTaskFormNumbers(form)).toEqual({});
    form.timeoutSeconds = "7201";
    form.maxContextFiles = "101";
    form.maxContextBytes = "1000001";
    form.budget = {
      ...form.budget,
      max_model_calls: 1001,
      max_seconds: 7201,
      max_context_chars: 999,
    };
    const errors = validateTaskFormNumbers(form);
    expect(errors.timeoutSeconds).toBe("超时秒数需在 1–7200 之间");
    expect(errors.maxContextFiles).toBe("上下文文件上限需为 1–100 的整数");
    expect(errors.maxContextBytes).toBe("上下文字节上限需为 1–1000000 的整数");
    expect(errors["budget.max_model_calls"]).toContain("0–1000");
    expect(errors["budget.max_seconds"]).toBe("时间上限需在 1–7200 秒之间");
    expect(errors["budget.max_context_chars"]).toContain("1000–5000000");
  });

  it("converts blank optional fields to null and defaults invalid numbers", () => {
    const form = emptyTaskForm();
    form.source = " /repo/x ";
    form.acceptance = " /repo/a.py ";
    form.targetProject = "  ";
    form.modelName = "";
    form.sourceCommit = " ";
    form.timeoutSeconds = "abc";
    form.maxContextFiles = "0";
    form.maxContextBytes = "not-a-number";
    form.scopeInclude = " a/** \n\n b/** ";
    const payload = draftPayloadFromForm(form);
    expect(payload.source).toBe("/repo/x");
    expect(payload.target_project).toBeNull();
    expect(payload.model_name).toBeNull();
    expect(payload.source_commit).toBeNull();
    expect(payload.timeout_seconds).toBe(300);
    expect(payload.max_context_files).toBe(1);
    expect(payload.max_context_bytes).toBe(40000);
    expect(payload.scope_include).toEqual(["a/**", "b/**"]);
  });
});
