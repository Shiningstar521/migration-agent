import { ShieldCheck } from "lucide-react";

import type { ValidationArtifact } from "../../api/types";
import { validationPassed } from "../../lib/validation";
import { Badge } from "../ui";

export function ValidationPanel({ validation }: { validation: ValidationArtifact | null }) {
  if (!validation) {
    return (
      <section id="review-validation" className="rounded-xl border border-line bg-surface p-4">
        <h3 className="flex items-center gap-2 text-[13.5px] font-semibold text-ink">
          <ShieldCheck size={16} className="text-ink3" />
          独立验收结果
        </h3>
        <p className="mt-2 text-[12.5px] text-ink3">暂无验收结果（可能缺少 result 产物）。</p>
      </section>
    );
  }
  const passed = validationPassed(validation) === true;
  const stdout = typeof validation.stdout === "string" ? validation.stdout : "";
  const stderr = typeof validation.stderr === "string" ? validation.stderr : "";
  return (
    <section id="review-validation" className="rounded-xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-[13.5px] font-semibold text-ink">
          <ShieldCheck size={16} className={passed ? "text-success" : "text-danger"} />
          独立验收结果
        </h3>
        <div className="flex items-center gap-2">
          <Badge tone={passed ? "success" : "danger"}>{passed ? "通过" : "未通过"}</Badge>
          <span className="font-mono text-[11.5px] text-ink3">
            返回码 {validation.returncode ?? "—"}
          </span>
        </div>
      </div>
      <div className="mt-3 space-y-2">
        <div>
          <p className="mb-1 text-[11px] text-ink3">stdout</p>
          <pre className="max-h-36 overflow-auto rounded-lg bg-muted p-3 font-mono text-[11.5px] leading-5 text-ink2">
            {stdout || "(空)"}
          </pre>
        </div>
        {stderr ? (
          <div>
            <p className="mb-1 text-[11px] text-ink3">stderr</p>
            <pre className="max-h-36 overflow-auto rounded-lg bg-danger-soft/50 p-3 font-mono text-[11.5px] leading-5 text-danger">
              {stderr}
            </pre>
          </div>
        ) : null}
      </div>
    </section>
  );
}
