import { Button } from "antd";

import "./PlanCard.css";

interface PlanCardProps {
  plan: Record<string, unknown> | null;
  canConfirm: boolean;
  busy: boolean;
  onApprove: () => void;
  onReject: () => void;
}

function nonEmptyString(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function stringList(value: unknown): string[] | null {
  if (!Array.isArray(value) || value.length === 0) {
    return null;
  }
  if (!value.every((item) => typeof item === "string" && item.trim())) {
    return null;
  }
  return value.map((item) => item.trim());
}

export function PlanCard({
  plan,
  canConfirm,
  busy,
  onApprove,
  onReject,
}: PlanCardProps) {
  const summary = plan ? nonEmptyString(plan.summary) : null;
  const files = plan ? stringList(plan.files) : null;
  const steps = plan ? stringList(plan.steps) : null;
  const validation = plan ? nonEmptyString(plan.validation) : null;
  const risks = plan ? stringList(plan.risks) : null;
  const hasVisibleContent = Boolean(summary || files || steps || validation || risks);

  return (
    <section className="plan-card" aria-labelledby="plan-card-title">
      <div className="plan-card__header">
        <div>
          <p className="plan-card__kicker mono">Plan / 人工确认点</p>
          <h2 id="plan-card-title" className="plan-card__title">
            迁移计划
          </h2>
        </div>
        <span className="plan-card__state mono">
          {canConfirm ? "等待人工确认" : "计划记录"}
        </span>
      </div>

      {!plan ? (
        <p className="plan-card__empty">模型尚未提交迁移计划。</p>
      ) : !hasVisibleContent ? (
        <p className="plan-card__empty">计划内容未提供可展示字段。</p>
      ) : (
        <div className="plan-card__grid">
          <div className="plan-card__main">
            {summary ? <p className="plan-card__summary">{summary}</p> : null}
            {steps ? (
              <section className="plan-block" aria-labelledby="plan-steps-title">
                <h3 id="plan-steps-title" className="plan-block__title">
                  执行步骤
                </h3>
                <ol className="plan-steps">
                  {steps.map((step, index) => (
                    <li key={`${index}-${step}`}>
                      <span className="plan-steps__index mono">
                        {String(index + 1).padStart(2, "0")}
                      </span>
                      <span>{step}</span>
                    </li>
                  ))}
                </ol>
              </section>
            ) : null}
            {validation ? (
              <section className="plan-block" aria-labelledby="plan-validation-title">
                <h3 id="plan-validation-title" className="plan-block__title">
                  验收方式
                </h3>
                <p className="plan-block__text">{validation}</p>
              </section>
            ) : null}
          </div>
          <aside className="plan-card__side">
            {files ? (
              <section className="plan-block" aria-labelledby="plan-files-title">
                <h3 id="plan-files-title" className="plan-block__title">
                  变更文件
                </h3>
                <ul className="plan-files">
                  {files.map((file) => (
                    <li key={file} className="mono">
                      {file}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
            {risks ? (
              <section className="plan-block" aria-labelledby="plan-risks-title">
                <h3 id="plan-risks-title" className="plan-block__title">
                  风险提示
                </h3>
                <ul className="plan-risks">
                  {risks.map((risk, index) => (
                    <li key={`${index}-${risk}`}>{risk}</li>
                  ))}
                </ul>
              </section>
            ) : null}
          </aside>
        </div>
      )}

      {canConfirm ? (
        <div className="plan-card__actions">
          <Button
            type="primary"
            autoInsertSpace={false}
            disabled={busy}
            onClick={onApprove}
          >
            批准并执行
          </Button>
          <Button autoInsertSpace={false} disabled={busy} onClick={onReject}>
            拒绝计划
          </Button>
          {busy ? <span className="plan-card__busy mono">正在提交…</span> : null}
        </div>
      ) : null}
    </section>
  );
}
