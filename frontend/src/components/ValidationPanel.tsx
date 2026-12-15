import type { ResultArtifact } from "../api/types";
import "./ValidationPanel.css";

interface ValidationPanelProps {
  validation: ResultArtifact["validation"] | null;
}

function asText(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

export function ValidationPanel({ validation }: ValidationPanelProps) {
  if (!validation || typeof validation !== "object") {
    return (
      <section className="validation-panel" data-testid="validation-panel" aria-label="验收结果">
        <p className="validation-panel__kicker mono">Validation / 验收结果</p>
        <p className="validation-panel__empty">未提供验收结果</p>
      </section>
    );
  }

  const passed = validation.passed;
  const statusLabel = passed === true ? "通过" : passed === false ? "未通过" : "未提供";
  const returncode =
    typeof validation.returncode === "number" || validation.returncode === null
      ? String(validation.returncode ?? "—")
      : "—";
  const stdout = asText(validation.stdout);
  const stderr = asText(validation.stderr);

  return (
    <section className="validation-panel" data-testid="validation-panel" aria-label="验收结果">
      <p className="validation-panel__kicker mono">Validation / 验收结果</p>
      <div className="validation-panel__head">
        <span
          className={
            passed === true
              ? "validation-panel__state validation-panel__state--pass"
              : "validation-panel__state validation-panel__state--fail"
          }
        >
          {statusLabel}
        </span>
        <dl className="validation-panel__facts">
          <div>
            <dt>返回码</dt>
            <dd className="mono">{returncode}</dd>
          </div>
          <div>
            <dt>超时</dt>
            <dd>{validation.timed_out === true ? "是" : "否"}</dd>
          </div>
        </dl>
      </div>
      {stdout ? (
        <details className="validation-panel__details">
          <summary>标准输出</summary>
          <pre className="validation-panel__output mono">{stdout}</pre>
        </details>
      ) : null}
      {stderr ? (
        <details className="validation-panel__details">
          <summary>标准错误</summary>
          <pre className="validation-panel__output mono">{stderr}</pre>
        </details>
      ) : null}
    </section>
  );
}
