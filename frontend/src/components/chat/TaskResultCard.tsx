import { CheckCircle2, Download, FileSearch, RotateCcw, ShieldCheck } from "lucide-react";

import type { ReviewSummaryResponse, Run } from "../../api/types";
import { formatNumber } from "../../lib/format";
import { validationPassed } from "../../lib/validation";
import { Badge, Button } from "../ui";

export function TaskResultCard({
  run,
  review,
  reviewError = null,
  onRetryReview,
  onOpenReview,
  onExport,
}: {
  run: Run;
  review: ReviewSummaryResponse | null;
  reviewError?: string | null;
  onRetryReview?: () => void;
  onOpenReview: () => void;
  onExport: () => void;
}) {
  const passed = validationPassed(review?.validation);
  const changedCount = review?.changed_files.length ?? 0;
  const additions = review?.total_additions ?? 0;
  const deletions = review?.total_deletions ?? 0;
  const sourceUnchanged = review?.source_unchanged ?? run.sourceUnchanged;
  const reviewFailed = review === null && Boolean(reviewError);
  const subtitle = reviewFailed
    ? `验收结果加载失败：${reviewError}`
    : passed === false
      ? sourceUnchanged === false
        ? "独立验收未通过，源仓库可能已发生变更"
        : "独立验收未通过，请查看验收输出"
      : passed === null
        ? review === null
          ? "正在读取验收结果…"
          : "未找到验收结果（result 产物缺失或未生成）"
        : sourceUnchanged === false
          ? "已通过独立验收，但源仓库可能已发生变更"
          : sourceUnchanged === null
            ? "已通过独立验收，源仓库状态待确认"
            : "已通过独立验收，源仓库保持未修改";

  return (
    <div className="animate-fade-up rounded-2xl border border-line bg-surface p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-success-soft text-success">
            <CheckCircle2 size={17} />
          </span>
          <div>
            <h3 className="text-[15px] font-semibold text-ink">任务已完成</h3>
            <p className="mt-0.5 text-xs text-ink3">{subtitle}</p>
          </div>
        </div>
        <Badge tone={reviewFailed || passed === false ? "danger" : passed === true ? "success" : "neutral"}>
          {reviewFailed
            ? "加载失败"
            : passed === false
              ? "验收未通过"
              : passed === true
                ? "验收通过"
                : review === null
                  ? "等待验收结果"
                  : "未找到验收结果"}
        </Badge>
      </div>

      {review !== null && reviewError ? (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">
          <span>刷新失败，重试：{reviewError}</span>
          {onRetryReview ? (
            <button type="button" className="font-medium underline" onClick={onRetryReview}>
              重试
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          { label: "变更文件", value: `${changedCount} 个` },
          {
            label: "代码行",
            value: (
              <span className="tabular-nums">
                <span className="text-success">+{additions}</span>{" "}
                <span className="text-danger">-{deletions}</span>
              </span>
            ),
          },
          {
            label: "模型 / 工具调用",
            value: (
              <span className="tabular-nums">
                {run.usage?.modelCalls ?? 0} / {run.usage?.toolCalls ?? 0} 次
              </span>
            ),
          },
          {
            label: "总 Token",
            value: <span className="tabular-nums">{formatNumber(run.usage?.totalTokens ?? 0)}</span>,
          },
        ].map((item) => (
          <div key={item.label} className="rounded-xl bg-muted/60 px-3 py-2.5">
            <p className="text-[11px] text-ink3">{item.label}</p>
            <p className="mt-1 text-[15px] font-semibold text-ink">{item.value}</p>
          </div>
        ))}
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        <span
          className={
            sourceUnchanged === false
              ? "flex items-center gap-1.5 text-xs text-danger"
              : sourceUnchanged === null
                ? "flex items-center gap-1.5 text-xs text-warning"
                : "flex items-center gap-1.5 text-xs text-success"
          }
        >
          <ShieldCheck size={14} />
          {sourceUnchanged === false
            ? "源仓库可能已发生变更，请检查"
            : sourceUnchanged === null
              ? "源仓库状态待确认"
              : "源仓库未改变 · 补丁仅存在于任务副本"}
        </span>
        <div className="flex gap-2">
          {reviewFailed && onRetryReview ? (
            <Button
              variant="secondary"
              size="sm"
              icon={<RotateCcw size={14} />}
              onClick={onRetryReview}
            >
              重试加载
            </Button>
          ) : null}
          <Button variant="secondary" size="sm" icon={<Download size={14} />} onClick={onExport}>
            导出补丁
          </Button>
          <Button variant="primary" size="sm" icon={<FileSearch size={14} />} onClick={onOpenReview}>
            查看结果审查
          </Button>
        </div>
      </div>
    </div>
  );
}
