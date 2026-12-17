import { useState } from "react";
import { useNavigate } from "react-router";
import { Check, ChevronDown, Cpu, Settings2 } from "lucide-react";

import { updateModelSettings } from "../../api/endpoints";
import { useModelSettings } from "../../hooks/useModelSettings";
import { errorMessage } from "../../lib/api";
import { cn } from "../../lib/cn";
import { QUICK_MODELS, quickModelPayload } from "../../lib/modelPresets";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../ui";

export function ComposerModelBadge({
  taskModelName,
  onError,
}: {
  taskModelName?: string | null;
  onError: (message: string | null) => void;
}) {
  const navigate = useNavigate();
  const { configured, modelName, apply } = useModelSettings();
  const [switching, setSwitching] = useState(false);
  const taskOverride = taskModelName?.trim() || "";
  const effectiveName = configured ? taskOverride || modelName || "未配置模型" : "未配置模型";

  const handlePick = async (item: (typeof QUICK_MODELS)[number]) => {
    if (!configured || switching) {
      navigate("/app/settings/model");
      return;
    }
    setSwitching(true);
    try {
      const next = await updateModelSettings(quickModelPayload(item));
      apply(next);
      onError(null);
    } catch (caught) {
      onError(errorMessage(caught, "切换模型失败"));
    } finally {
      setSwitching(false);
    }
  };

  const trigger = (
    <button
      type="button"
      aria-label="当前模型与切换"
      disabled={switching}
      className="flex min-w-0 items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs transition-colors hover:bg-muted disabled:opacity-60"
    >
      <Cpu size={14} className={configured ? "shrink-0 text-ink3" : "shrink-0 text-danger"} />
      <span
        className={cn(
          "max-w-[190px] truncate font-medium",
          configured ? "text-ink2" : "text-danger",
        )}
        title={effectiveName}
      >
        {effectiveName}
      </span>
      {configured ? <ChevronDown size={13} className="shrink-0 text-ink3" /> : null}
    </button>
  );

  if (!configured) {
    return (
      <button
        type="button"
        aria-label="当前模型与切换"
        onClick={() => navigate("/app/settings/model")}
        className="flex min-w-0 items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs transition-colors hover:bg-muted"
      >
        <Cpu size={14} className="shrink-0 text-danger" />
        <span className="max-w-[190px] truncate font-medium text-danger" title="未配置模型">
          未配置模型
        </span>
      </button>
    );
  }

  if (taskOverride) {
    return (
      <button
        type="button"
        aria-label="当前模型与切换"
        title={`当前任务指定模型 ${taskOverride}；全局快捷切换不会影响此任务，可在模型设置页调整全局默认，或在草稿编辑中清空任务级模型名称。`}
        onClick={() => navigate("/app/settings/model")}
        className="flex min-w-0 items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs transition-colors hover:bg-muted"
      >
        <Cpu size={14} className="shrink-0 text-ink3" />
        <span className="max-w-[190px] truncate font-medium text-ink2" title={effectiveName}>
          {effectiveName}
        </span>
        <span className="shrink-0 rounded bg-muted px-1 py-0.5 text-[11px] text-ink3">
          任务指定
        </span>
      </button>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" sideOffset={8} className="w-60">
        <DropdownMenuLabel>切换模型</DropdownMenuLabel>
        {QUICK_MODELS.map((item) => (
          <DropdownMenuItem key={item.label} onSelect={() => void handlePick(item)}>
            <span className="min-w-0 flex-1 truncate">{item.label}</span>
            {modelName === item.label ? <Check size={14} className="shrink-0 text-accent" /> : null}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => navigate("/app/settings/model")}>
          <Settings2 size={14} className="text-ink3" />
          模型设置…
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
