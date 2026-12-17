import { AlertCircle, Settings2 } from "lucide-react";

interface ModelConfigNoticeProps {
  editing: boolean;
  configured: boolean;
  modelLoading: boolean;
  modelLoadFailed: boolean;
  onRetry: () => void;
  onOpenSettings: () => void;
}

/** Model configuration alerts for the task create/edit page. */
export function ModelConfigNotice({
  editing,
  configured,
  modelLoading,
  modelLoadFailed,
  onRetry,
  onOpenSettings,
}: ModelConfigNoticeProps) {
  if (modelLoadFailed) {
    return (
      <div
        role="alert"
        className="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-warning/40 border-l-4 border-l-warning bg-warning-soft px-4 py-3 text-[13px] font-medium leading-5 text-warning"
      >
        <AlertCircle size={17} className="shrink-0" />
        <span className="min-w-0 flex-1">
          模型配置加载失败，暂时无法确认模型是否已配置，请重试或前往模型设置。
        </span>
        <div className="flex shrink-0 flex-wrap gap-2">
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-warning/30 bg-surface px-3 py-1.5 text-[12px] font-medium text-warning transition-colors hover:bg-warning-soft"
          >
            重试
          </button>
          <button
            type="button"
            onClick={onOpenSettings}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-warning/30 bg-surface px-3 py-1.5 text-[12px] font-medium text-warning transition-colors hover:bg-warning-soft"
          >
            <Settings2 size={13} />
            去设置模型
          </button>
        </div>
      </div>
    );
  }
  if (!configured && !modelLoading) {
    return (
      <div
        role="alert"
        className="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-danger/40 border-l-4 border-l-danger bg-danger-soft px-4 py-3 text-[13px] font-medium leading-5 text-danger"
      >
        <AlertCircle size={17} className="shrink-0" />
        <span className="min-w-0 flex-1">
          {editing
            ? "尚未配置模型，保存草稿后仍需完成模型设置才能开始任务。"
            : "尚未配置模型，请先完成模型设置后再创建任务。"}
        </span>
        <button
          type="button"
          onClick={onOpenSettings}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-danger/30 bg-surface px-3 py-1.5 text-[12px] font-medium text-danger transition-colors hover:bg-danger-soft"
        >
          <Settings2 size={13} />
          去设置模型
        </button>
      </div>
    );
  }
  return null;
}
