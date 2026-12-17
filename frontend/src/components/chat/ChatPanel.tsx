import { useState } from "react";
import { useNavigate } from "react-router";
import { Settings2 } from "lucide-react";

import type { ChatMessage, ReviewSummaryResponse, Run, Task } from "../../api/types";
import type { ActionError } from "../../hooks/useTaskWorkspace";
import { useModelSettings } from "../../hooks/useModelSettings";
import { buildBudgetRetryPath } from "../../lib/budgetRetry";
import { requestOpenAccessTokenDialog } from "../../lib/token";
import { Alert, Button } from "../ui";
import { ChatComposer } from "./ChatComposer";
import { ChatMessageList } from "./ChatMessageList";
import { RunStatusCard } from "./RunStatusCard";

export interface ChatPanelProps {
  task: Task;
  run: Run | null;
  messages: ChatMessage[];
  messagesLoading: boolean;
  messagesHasMore: boolean;
  loadingEarlier: boolean;
  onLoadEarlier: () => void;
  streaming: boolean;
  chatError: string | null;
  onSend: (content: string) => Promise<boolean>;
  onStop: () => void;
  review: ReviewSummaryResponse | null;
  reviewError?: string | null;
  onRetryReview?: () => void;
  busy: boolean;
  actionError: ActionError | null;
  onOpenSettings: () => void;
  onApprove: () => void;
  onReject: () => void;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
  onBudgetTopup: (increments: {
    max_model_calls?: number;
    max_tool_calls?: number;
    max_repair_rounds?: number;
    max_execute_turns?: number;
    max_tokens?: number;
    max_seconds?: number;
  }) => void;
  onRedeliver: () => void;
  onStart: (description: string) => Promise<boolean>;
  onOpenReview: () => void;
  onExport: () => void;
  runMissing: boolean;
  pageError?: string | null;
  blockedNotice?: string | null;
  exportError?: string | null;
}

export function ChatPanel(props: ChatPanelProps) {
  const {
    task,
    run,
    messages,
    messagesLoading,
    messagesHasMore,
    loadingEarlier,
    onLoadEarlier,
    streaming,
    chatError,
    onSend,
    onStop,
    review,
    reviewError,
    onRetryReview,
    busy,
    actionError,
    onOpenSettings,
    runMissing,
    blockedNotice,
    exportError,
    pageError,
  } = props;
  const navigate = useNavigate();
  const { configured: modelConfigured } = useModelSettings();
  const [input, setInput] = useState("");
  const [modelError, setModelError] = useState<string | null>(null);
  const centered = !run && messages.length === 0 && !task.description;
  const hasNotices = Boolean(
    runMissing || blockedNotice || actionError || chatError || modelError || exportError || pageError,
  );

  const focusComposer = () => {
    const element = document.getElementById("chat-composer-input");
    element?.scrollIntoView({ behavior: "smooth", block: "center" });
    element?.focus();
  };

  const notices = (
    <div className="space-y-2.5">
      {runMissing ? (
        <Alert tone="info">指定的运行记录不存在，已显示最新运行。</Alert>
      ) : null}
      {pageError ? <Alert tone="danger">{pageError}</Alert> : null}
      {blockedNotice ? <Alert tone="info">{blockedNotice}</Alert> : null}
      {actionError ? (
        <Alert
          tone="danger"
          action={
            actionError.code === "model_not_configured" ? (
              <Button variant="secondary" size="sm" icon={<Settings2 size={13} />} onClick={onOpenSettings}>
                去设置模型
              </Button>
            ) : actionError.message.includes("访问令牌") ? (
              <Button variant="secondary" size="sm" onClick={requestOpenAccessTokenDialog}>
                配置访问令牌
              </Button>
            ) : null
          }
        >
          {actionError.message}
          {actionError.details?.length ? (
            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[12px]">
              {actionError.details.map((detail) => (
                <li key={detail}>{detail}</li>
              ))}
            </ul>
          ) : null}
        </Alert>
      ) : null}
      {chatError ? (
        <Alert
          tone="danger"
          action={
            chatError.includes("访问令牌") ? (
              <Button variant="secondary" size="sm" onClick={requestOpenAccessTokenDialog}>
                配置访问令牌
              </Button>
            ) : null
          }
        >
          {chatError}
        </Alert>
      ) : null}
      {modelError ? <Alert tone="danger">{modelError}</Alert> : null}
      {exportError ? <Alert tone="danger">{exportError}</Alert> : null}
    </div>
  );

  const composer = (
    <ChatComposer
      task={task}
      run={run}
      input={input}
      onInputChange={setInput}
      centered={centered}
      streaming={streaming}
      historyLoading={messagesLoading}
      modelConfigured={modelConfigured}
      busy={busy}
      onSend={onSend}
      onStop={onStop}
      onStart={props.onStart}
      onPause={props.onPause}
      onResume={props.onResume}
      onCancel={props.onCancel}
      onModelError={setModelError}
    />
  );

  if (centered) {
    return (
      <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-6 py-10">
        <div className="w-full max-w-[680px] text-center">
          <h2 className="text-[28px] font-semibold leading-tight tracking-tight text-ink">
            这个任务要做什么？
          </h2>
          <p className="mx-auto mt-2.5 max-w-md text-[13.5px] leading-6 text-ink2">
            任务草稿已创建，还没有开始执行。点击「开始任务」，Agent 会先做静态分析并生成迁移计划，经你确认后才会修改代码。
          </p>
          {hasNotices ? <div className="mt-4 text-left">{notices}</div> : null}
          <div className="mt-7 text-left">{composer}</div>
          {!modelConfigured ? (
            <p className="mt-3 text-xs text-danger">
              当前未配置模型，请先前往「模型设置」完成配置后再开始任务。
            </p>
          ) : null}
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {hasNotices ? <div className="shrink-0 px-4 pt-3 sm:px-6">{notices}</div> : null}
      <ChatMessageList
        conversationKey={task.id}
        description={task.description}
        messages={messages}
        loading={messagesLoading}
        hasMore={messagesHasMore}
        loadingEarlier={loadingEarlier}
        onLoadEarlier={onLoadEarlier}
      >
        {run ? (
          <RunStatusCard
            task={task}
            run={run}
            review={review}
            reviewError={reviewError}
            onRetryReview={onRetryReview}
            handlers={{
              busy,
              onApprove: props.onApprove,
              onReject: props.onReject,
              onPause: props.onPause,
              onResume: props.onResume,
              onRedeliver: props.onRedeliver,
              onOpenReview: props.onOpenReview,
              onExport: props.onExport,
              onAsk: focusComposer,
              onRetryBudget: () => navigate(buildBudgetRetryPath(task.id, run.stopReason)),
              onBudgetTopup: props.onBudgetTopup,
              onStop: props.onCancel,
              onNewTask: () => navigate(`/app/tasks/new?from=${encodeURIComponent(task.id)}`),
            }}
          />
        ) : null}
      </ChatMessageList>

      <div className="shrink-0 px-4 pb-5 pt-1 sm:px-6">
        <div className="mx-auto w-full max-w-[760px]">{composer}</div>
      </div>
    </div>
  );
}
