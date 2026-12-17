import { ArrowRight } from "lucide-react";

import { SCENARIOS, TECH_GROUPS } from "./landingData";

function CodeBlock({ label, code, tone }: { label: string; code: string; tone: "danger" | "success" }) {
  return (
    <div className="min-w-0 flex-1 rounded-lg border border-line bg-bg p-4">
      <p className={`mb-2 font-mono text-[11px] font-medium ${tone === "danger" ? "text-danger" : "text-success"}`}>
        {label}
      </p>
      <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-6 text-ink2">{code}</pre>
    </div>
  );
}

function TechMarquee() {
  const allItems = TECH_GROUPS.flatMap((group) => group.items);
  const items = [...allItems, ...allItems];
  return (
    <div className="overflow-hidden py-6">
      <div className="animate-marquee flex w-max gap-3">
        {items.map((item, index) => (
          <span
            key={`${item}-${index}`}
            className="shrink-0 rounded-lg border border-line bg-surface px-5 py-2.5 text-[13px] text-ink2"
          >
            {item}
          </span>
        ))}
      </div>
    </div>
  );
}

/** Scenario cards in a full-width row, with an auto-scrolling tech-stack marquee below. */
export function ScenariosTech() {
  return (
    <div>
      <p className="font-mono text-xs tracking-widest text-accent">USE CASES</p>
      <h2 className="mt-2 text-[26px] font-semibold tracking-tight text-ink sm:text-[32px]">
        覆盖真实的迁移场景
      </h2>

      <div className="mx-auto mt-8 grid min-w-0 max-w-[1500px] grid-cols-1 gap-4 md:grid-cols-3">
        {SCENARIOS.map((scenario) => (
          <div key={scenario.title} className="flex min-h-[260px] min-w-0 flex-col rounded-2xl border border-line bg-surface p-6">
            <div className="mb-4 flex flex-wrap items-center gap-2">
              <span className="rounded-md bg-muted px-2 py-0.5 text-[11px] text-ink2">{scenario.tag}</span>
              <span className="break-all font-mono text-[13px] font-medium text-ink">{scenario.title}</span>
            </div>
            <div className="flex items-stretch gap-2.5">
              <CodeBlock label="V1" code={scenario.from} tone="danger" />
              <span className="flex shrink-0 items-center text-ink3">
                <ArrowRight size={16} />
              </span>
              <CodeBlock label="V2" code={scenario.to} tone="success" />
            </div>
            <p className="mt-auto pt-4 text-[13px] leading-7 text-ink2">{scenario.text}</p>
          </div>
        ))}
      </div>

      <div className="mt-10">
        <p className="font-mono text-xs tracking-widest text-accent">BUILT WITH</p>
        <h3 className="mt-2 text-[19px] font-semibold text-ink">熟悉的技术栈，本地离线可用</h3>
        <div className="mt-5">
          <TechMarquee />
        </div>
      </div>
    </div>
  );
}
