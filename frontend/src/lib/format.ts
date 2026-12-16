import type { TaskStatus } from "../api/types";

export interface StatusMeta {
  label: string;
  dot: string;
  text: string;
  badge: "neutral" | "info" | "success" | "warning" | "danger" | "accent";
}

export const STATUS_META: Record<TaskStatus, StatusMeta> = {
  pending: { label: "草稿", dot: "bg-ink3", text: "text-ink3", badge: "neutral" },
  queued: { label: "排队中", dot: "bg-info", text: "text-info", badge: "info" },
  running: { label: "运行中", dot: "bg-accent", text: "text-accent", badge: "accent" },
  awaiting_confirmation: {
    label: "等待确认",
    dot: "bg-warning",
    text: "text-warning",
    badge: "warning",
  },
  paused: { label: "任务暂停中", dot: "bg-warning", text: "text-warning", badge: "warning" },
  interrupted: { label: "已中断", dot: "bg-warning", text: "text-warning", badge: "warning" },
  succeeded: { label: "已完成", dot: "bg-success", text: "text-success", badge: "success" },
  failed: { label: "失败", dot: "bg-danger", text: "text-danger", badge: "danger" },
  cancelled: { label: "已取消", dot: "bg-ink3", text: "text-ink3", badge: "neutral" },
};

export function statusMeta(status: string): StatusMeta {
  return STATUS_META[status as TaskStatus] ?? STATUS_META.pending;
}

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) {
    return "";
  }
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) {
    return "";
  }
  const diff = Date.now() - then;
  if (diff < 60_000) {
    return "刚刚";
  }
  if (diff < 3_600_000) {
    return `${Math.floor(diff / 60_000)} 分钟前`;
  }
  if (diff < 86_400_000) {
    return `${Math.floor(diff / 3_600_000)} 小时前`;
  }
  return `${Math.floor(diff / 86_400_000)} 天前`;
}

export function clockTime(iso: string | null | undefined): string {
  if (!iso) {
    return "--:--:--";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "--:--:--";
  }
  return date.toLocaleTimeString("zh-CN", { hour12: false });
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatNumber(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "0";
  }
  return value.toLocaleString("en-US");
}

export function shortId(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  return value.slice(0, 8);
}
