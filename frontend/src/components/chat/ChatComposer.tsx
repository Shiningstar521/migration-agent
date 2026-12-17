import { useState } from "react";
import { useNavigate } from "react-router";
import {
  Pause,
  Play,
  Plus,
  RotateCcw,
  SendHorizontal,
  Square,
  Trash2,
} from "lucide-react";

import type { Run, Task } from "../../api/types";
import { buildBudgetRetryPath } from "../../lib/budgetRetry";
import { composerAction } from "../../lib/composerAction";
import { availableRunActions } from "../../lib/runActions";
import { Button, Modal } from "../ui";
import { ComposerModelBadge } from "./ComposerModelBadge";

export interface ChatComposerProps {
  task: Task;
  run: Run | null;
  input: string;
  onInputChange: (value: string) => void;
  centered: boolean;
  streaming: boolean;
  historyLoading: boolean;
  modelConfigured: boolean;
  busy: boolean;
  onSend: (content: string) => Promise<boolean>;
  onStop: () => void;
  onStart: (description: string) => Promise<boolean>;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
  onModelError: (message: string | null) => void;
}

export function ChatComposer({
  task,
  run,
  input,
  onInputChange,
  centered,
  streaming,
  historyLoading,
  modelConfigured,
  busy,
  onSend,
  onStop,
  onStart,
  onPause,
  onResume,
  onCancel,
  onModelError,
}: ChatComposerProps) {
  const navigate = useNavigate();
  const [cancelOpen, setCancelOpen] = useState(false);
  const draftMode = !run && task.status === "pending";
  const action = composerAction(run, task);
  const runActions = availableRunActions(run);

  const handleSend = async () => {
    if (historyLoading) {
      return;
    }
    const accepted = await onSend(input);
    if (accepted) {
      onInputChange("");
    }
  };

  const handlePrimary = async () => {
    if (action.kind === "start") {
      if (!modelConfigured || busy) {
        return;
      }
      const started = await onStart(input);
      if (started) {
        onInputChange("");
      }
      return;
    }
    if (action.kind === "pause") {
      onPause();
      return;
    }
    if (action.kind === "resume") {
      onResume();
      return;
    }
    if (action.kind === "new") {
      if (run) {
        const isBudget = run.errorCode === "budget_exhausted";
        navigate(
          isBudget
            ? buildBudgetRetryPath(task.id, run.stopReason)
            : `/app/tasks/new?from=${encodeURIComponent(task.id)}`,
        );
      } else {
        navigate(`/app/tasks/new?from=${encodeURIComponent(task.id)}`);
      }
    }
  };

  const primaryDisabled =
    action.disabled ||
    busy ||
    (action.kind === "start" && !modelConfigured);
  const primaryTitle =
    action.kind === "start" && !modelConfigured ? "请先完成模型设置" : undefined;
  const primaryIcon =
    action.kind === "pause" ? (
      <Pause size={14} />
    ) : action.id === "resume_interrupted" ? (
      <RotateCcw size={14} />
    ) : action.kind === "resume" ? (
      <Play size={14} />
    ) : action.kind === "new" ? (
      <Plus size={14} />
    ) : action.kind === "start" ? (
      <Play size={14} />
    ) : undefined;

  const sendDisabled =
    !input.trim() || streaming || historyLoading || !modelConfigured || busy;
  const sendTitle = historyLoading
    ? "正在加载对话记录…"
    : !modelConfigured
      ? "请先完成模型设置"
      : streaming
        ? "正在生成回复…"
        : draftMode
          ? "向 Agent 咨询这个迁移任务（Enter）"
          : "发送（Enter）";

  const rows = Math.min(6, Math.max(2, input.split("\n").length));

  return (
    <>
      <div className="rounded-2xl bg-surface p-3">
        <textarea
          id="chat-composer-input"
          aria-label="消息输入"
          rows={rows}
          maxLength={4000}
          value={input}
          onChange={(event) => onInputChange(event.target.value)}
          onKeyDown={(event) => {
            // Do not send while an IME composition (e.g. Chinese pinyin) is active.
            if (event.nativeEvent.isComposing || event.keyCode === 229) {
              return;
            }
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              void handleSend();
            }
          }}
          placeholder={
            draftMode
              ? "填写任务说明后点「开始任务」，或按 Enter 先向 Agent 咨询这个迁移…"
              : centered
                ? "问问 Agent：这个迁移要怎么做？"
                : "问问 Agent：现在执行到哪个阶段了？出现了什么状态？"
          }
          className="block max-h-40 w-full resize-none border-0 bg-transparent px-1.5 py-1 text-[14px] leading-6 text-ink placeholder:text-ink3"
        />
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
          <ComposerModelBadge taskModelName={task.modelName} onError={onModelError} />

          <div className="flex flex-wrap items-center gap-1.5">
            {runActions.canCancel ? (
              <Button
                variant="ghost"
                size="sm"
                icon={<Trash2 size={13} />}
                disabled={busy}
                onClick={() => setCancelOpen(true)}
              >
                取消任务
              </Button>
            ) : null}
            {streaming ? (
              <button
                type="button"
                onClick={onStop}
                aria-label="停止生成"
                title="停止生成"
                className="flex h-8 w-8 items-center justify-center rounded-lg text-ink2 transition-colors hover:bg-muted"
              >
                <Square size={13} />
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleSend()}
                disabled={sendDisabled}
                aria-label="发送消息"
                title={sendTitle}
                className="flex h-8 w-8 items-center justify-center rounded-lg text-ink2 transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-35"
              >
                <SendHorizontal size={16} />
              </button>
            )}
            <Button
              variant={action.id === "pause" ? "secondary" : "primary"}
              size="sm"
              icon={primaryIcon}
              disabled={primaryDisabled}
              loading={action.loading}
              title={primaryTitle}
              onClick={() => void handlePrimary()}
            >
              {action.label}
            </Button>
          </div>
        </div>
      </div>

      <Modal
        open={cancelOpen}
        onClose={() => {
          if (!busy) {
            setCancelOpen(false);
          }
        }}
        title="取消任务？"
      >
        <p className="text-[13px] leading-6 text-ink2">
          取消后运行会在下一个协作边界停止，已完成的工作保留在任务副本中。此操作不可恢复。
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" disabled={busy} onClick={() => setCancelOpen(false)}>
            暂不取消
          </Button>
          <Button
            variant="danger"
            loading={busy}
            onClick={() => {
              onCancel();
              setCancelOpen(false);
            }}
          >
            确认取消
          </Button>
        </div>
      </Modal>
    </>
  );
}
