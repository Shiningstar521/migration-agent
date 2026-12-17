import { useEffect, useState } from "react";
import { CheckCircle2, ShieldCheck } from "lucide-react";

import { useMediaQuery } from "../../hooks/useMediaQuery";
import { cn } from "../../lib/cn";
import { LIFECYCLE_STEPS } from "./landingData";

function AnalyzePreview() {
  const files = [
    ["sample_app/models.py", "2 处"],
    ["sample_app/schemas.py", "1 处"],
    ["tests/test_contract.py", "只读"],
  ];
  return (
    <div className="space-y-2 text-[12px] text-ink2">
      {files.map(([path, tag]) => (
        <div key={path} className="flex items-center justify-between gap-2 rounded-lg bg-muted/60 px-3 py-2">
          <span className="truncate font-mono text-[11.5px]">{path}</span>
          <span className="shrink-0 rounded bg-accent-soft px-1.5 py-0.5 text-[11px] text-accent">{tag}</span>
        </div>
      ))}
    </div>
  );
}

function PlanPreview() {
  const steps = ["迁移模型定义 sample_app/models.py", "迁移子类配置 sample_app/schemas.py", "运行独立验收 test_contract.py"];
  return (
    <div className="space-y-2 text-[12px] text-ink2">
      {steps.map((step, index) => (
        <div key={step} className="flex items-center gap-2.5 rounded-lg bg-muted/60 px-3 py-2">
          <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-surface text-[11px] font-semibold text-accent">
            {index + 1}
          </span>
          <span className="truncate">{step}</span>
        </div>
      ))}
    </div>
  );
}

function ConfirmPreview() {
  return (
    <div className="space-y-3">
      <p className="text-[13px] text-ink2">计划已生成，等待人工确认。批准后才会修改代码。</p>
      <div className="flex flex-wrap gap-2">
        <span className="rounded-lg border border-line px-3 py-1.5 text-xs text-ink2">拒绝计划</span>
        <span className="rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-bg">批准并执行</span>
      </div>
      <p className="text-[11px] text-ink3">源仓库保持只读 · 未经批准不落盘</p>
    </div>
  );
}

function ExecutePreview() {
  const events = ["model_response · 生成迁移补丁", "tool_call · 写入副本 models.py", "tool_call · 写入副本 schemas.py"];
  return (
    <div className="space-y-2">
      {events.map((event, index) => (
        <div key={event} className="flex items-center gap-2 rounded-lg bg-muted/60 px-3 py-2 text-[12px] text-ink2">
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
          <span className="font-mono text-[11px] text-ink3">0{index + 1}</span>
          <span className="truncate">{event}</span>
        </div>
      ))}
    </div>
  );
}

function VerifyPreview() {
  return (
    <div className="space-y-2 text-[12px] text-ink2">
      <div className="flex items-center gap-2 rounded-lg bg-success-soft px-3 py-2 text-success">
        <CheckCircle2 size={15} /> 验收契约通过 · test_contract.py
      </div>
      <div className="flex items-center gap-2 rounded-lg bg-muted/60 px-3 py-2">
        <ShieldCheck size={15} className="text-accent" /> 副本外独立运行 · 结果可信
      </div>
    </div>
  );
}

function ReviewPreview() {
  return (
    <div className="space-y-2 font-mono text-[11.5px] leading-6">
      <div className="rounded-lg bg-muted/60 px-3 py-2">
        <div className="text-ink3">sample_app/models.py</div>
        <div className="text-success">+ @field_validator("price")</div>
        <div className="text-danger">- @validator("price")</div>
      </div>
      <div className="flex items-center justify-between text-[12px] text-ink2">
        <span className="text-success">+18 / -12</span>
        <span className="rounded-lg bg-accent px-2.5 py-1 font-sans font-medium text-bg">导出 agent.diff</span>
      </div>
    </div>
  );
}

const PREVIEWS = [AnalyzePreview, PlanPreview, ConfirmPreview, ExecutePreview, VerifyPreview, ReviewPreview];
const PANEL_LABELS = [
  "analysis · 只读候选扫描",
  "plan · 可审阅计划",
  "approval · 人工确认",
  "execution · 实时事件流",
  "verification · 独立验收",
  "review · diff 导出",
];
const SLIDE_OFFSET = [
  "translate-x-0",
  "-translate-x-[14.2857%]",
  "-translate-x-[28.5714%]",
  "-translate-x-[42.8571%]",
  "-translate-x-[57.1429%]",
  "-translate-x-[71.4286%]",
  "-translate-x-[85.7143%]",
];
const CAROUSEL_STEPS = [...LIFECYCLE_STEPS, LIFECYCLE_STEPS[0]];
const CAROUSEL_PREVIEWS = [...PREVIEWS, PREVIEWS[0]];
const CAROUSEL_LABELS = [...PANEL_LABELS, PANEL_LABELS[0]];

/** Auto-advancing horizontal carousel of the six migration stages. */
export function LifecycleShowcase() {
  const [active, setActive] = useState(0);
  const [instant, setInstant] = useState(false);
  const [paused, setPaused] = useState(false);
  const reduceMotion = useMediaQuery("(prefers-reduced-motion: reduce)");

  useEffect(() => {
    if (paused || reduceMotion) {
      return;
    }
    if (active >= CAROUSEL_STEPS.length - 1) {
      const reset = window.setTimeout(() => {
        setInstant(true);
        setActive(0);
      }, 1500);
      return () => window.clearTimeout(reset);
    }
    const next = window.setTimeout(() => setActive(active + 1), 3200);
    return () => window.clearTimeout(next);
  }, [active, paused, reduceMotion]);

  useEffect(() => {
    if (!instant) {
      return;
    }
    const settle = window.setTimeout(() => setInstant(false), 50);
    return () => window.clearTimeout(settle);
  }, [instant]);

  return (
    <div onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
      <div className="mb-8 text-center">
        <p className="font-mono text-xs tracking-widest text-accent">LIFECYCLE</p>
        <h2 className="mt-2 text-[26px] font-semibold tracking-tight text-ink sm:text-[32px]">
          六步完成一次可审计的迁移
        </h2>
      </div>

      <div className="overflow-hidden">
        <div
          className={cn(
            "flex w-[700%] transition-transform duration-[1400ms] ease-out motion-reduce:transition-none",
            !instant && SLIDE_OFFSET[active],
            instant && "transition-none",
          )}
        >
          {CAROUSEL_STEPS.map((step, index) => {
            const Icon = step.icon;
            const Preview = CAROUSEL_PREVIEWS[index];
            return (
              <div key={`${step.title}-${index}`} className="w-1/7 shrink-0">
                <div className="mx-auto grid max-w-[1080px] gap-6 px-6 sm:px-10 lg:grid-cols-[0.9fr_1.1fr] lg:items-center">
                  <div className="min-w-0 lg:pl-6">
                    <div className="mb-2 flex items-center gap-2 text-accent">
                      <Icon size={18} />
                      <span className="text-[13px] font-medium">迁移阶段</span>
                    </div>
                    <h3 className="text-xl font-semibold text-ink">{step.title}</h3>
                    <p className="mt-2 max-w-md text-[13px] leading-6 text-ink2">{step.description}</p>
                    <ul className="mt-4 space-y-2">
                      {step.details.map((detail) => (
                        <li key={detail} className="flex items-center gap-2 text-[13px] leading-6 text-ink2">
                          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                          {detail}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <div className="min-w-0">
                    <div className="overflow-hidden rounded-2xl border border-line bg-surface shadow-[var(--shadow-popover)]">
                      <div className="flex items-center gap-2 border-b border-line bg-muted/50 px-4 py-2.5">
                        <span className="flex gap-1.5">
                          <span className="h-2 w-2 rounded-full bg-line2" />
                          <span className="h-2 w-2 rounded-full bg-line2" />
                          <span className="h-2 w-2 rounded-full bg-line2" />
                        </span>
                        <span className="ml-1 font-mono text-[11px] text-ink3">{CAROUSEL_LABELS[index]}</span>
                      </div>
                      <div className="min-h-[228px] p-4 text-[12px] leading-6 text-ink2 sm:p-5">
                        <Preview />
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="mt-6 flex justify-center gap-2" role="tablist" aria-label="迁移生命周期">
        {LIFECYCLE_STEPS.map((step, index) => (
          <button
            key={step.title}
            type="button"
            role="tab"
            aria-label={step.title}
            aria-selected={index === active}
            onClick={() => setActive(index)}
            className={cn(
              "h-2 rounded-full transition-all",
              index === active ? "w-6 bg-accent" : "w-2 bg-line2 hover:opacity-70",
            )}
          />
        ))}
      </div>
    </div>
  );
}
