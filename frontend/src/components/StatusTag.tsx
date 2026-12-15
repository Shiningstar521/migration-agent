import "./StatusTag.css";

const STATUS_META: Record<string, { label: string; tone: string }> = {
  pending: { label: "待处理", tone: "neutral" },
  queued: { label: "排队中", tone: "neutral" },
  running: { label: "执行中", tone: "info" },
  awaiting_confirmation: { label: "等待确认", tone: "copper" },
  interrupted: { label: "已中断", tone: "warning" },
  succeeded: { label: "成功", tone: "success" },
  failed: { label: "失败", tone: "error" },
  cancelled: { label: "已取消", tone: "neutral" },
};

export function StatusTag({ status }: { status: string }) {
  const meta = STATUS_META[status];
  const tone = meta?.tone ?? "unknown";
  return (
    <span className={`status-tag status-tag--${tone}`} data-status={status}>
      {meta?.label ?? status}
    </span>
  );
}
