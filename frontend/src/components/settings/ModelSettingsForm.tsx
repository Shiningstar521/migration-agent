import { useEffect, useState } from "react";

import { ApiClientError } from "../../api/client";
import {
  deleteModelSettings,
  getModelSettings,
  testModelSettings,
  updateModelSettings,
} from "../../api/endpoints";
import type { ModelSettings } from "../../api/types";
import { useModelSettings } from "../../hooks/useModelSettings";
import { errorMessage, isUnauthorized } from "../../lib/api";
import { presetOf } from "../../lib/modelPresets";
import {
  TEST_REASON_MESSAGES,
  buildModelUpdatePayload,
  serverFieldErrors,
  validateModelForm,
  type ModelFormValues,
} from "../../lib/modelSettingsForm";
import { requestOpenAccessTokenDialog } from "../../lib/token";
import { Alert, Button, Disclosure, Field, inputCls } from "../ui";
import { ModelConnectionFields } from "./ModelConnectionFields";
import { ModelSettingsActions } from "./ModelSettingsActions";

interface TestResult {
  ok: boolean;
  message: string;
}

export function ModelSettingsForm({ settings }: { settings: ModelSettings }) {
  const { apply } = useModelSettings();
  const [values, setValues] = useState<ModelFormValues>({
    provider: settings.provider || "deepseek",
    baseUrl: settings.baseUrl,
    modelName: settings.model,
    apiKey: "",
    timeoutSeconds: String(settings.timeoutSeconds),
    maxRetries: String(settings.maxRetries),
  });
  const [showKey, setShowKey] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [savedNotice, setSavedNotice] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [authError, setAuthError] = useState(false);
  const busy = testing || saving;

  // Keep the form in sync when settings change externally (focus refresh/apply).
  useEffect(() => {
    setValues((prev) => ({
      ...prev,
      provider: settings.provider || "deepseek",
      baseUrl: settings.baseUrl,
      modelName: settings.model,
      timeoutSeconds: String(settings.timeoutSeconds),
      maxRetries: String(settings.maxRetries),
    }));
  }, [
    settings.baseUrl,
    settings.maxRetries,
    settings.model,
    settings.provider,
    settings.timeoutSeconds,
  ]);

  const set = <K extends keyof ModelFormValues>(key: K, value: ModelFormValues[K]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
  };

  const resetFromSettings = (next: ModelSettings) => {
    setValues({
      provider: next.provider || "deepseek",
      baseUrl: next.baseUrl,
      modelName: next.model,
      apiKey: "",
      timeoutSeconds: String(next.timeoutSeconds),
      maxRetries: String(next.maxRetries),
    });
  };

  const handleProviderChange = (nextProvider: string) => {
    if (nextProvider === "custom") {
      set("provider", nextProvider);
      return;
    }
    const preset = presetOf(nextProvider);
    setValues((prev) => ({
      ...prev,
      provider: nextProvider,
      baseUrl: preset.baseUrl,
      modelName: preset.model,
    }));
  };

  const handleTest = async () => {
    const nextErrors = validateModelForm(values, settings.configured);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      return;
    }
    setTesting(true);
    setTestResult(null);
    setAuthError(false);
    try {
      const result = await testModelSettings(buildModelUpdatePayload(values));
      setTestResult({
        ok: true,
        message: `连接成功 · ${result.model} · 延迟 ${result.latency_ms} ms`,
      });
    } catch (caught) {
      if (isUnauthorized(caught)) {
        setAuthError(true);
      }
      if (caught instanceof ApiClientError && caught.code === "model_test_failed") {
        const reason = typeof caught.detail?.reason === "string" ? caught.detail.reason : "";
        setTestResult({
          ok: false,
          message: TEST_REASON_MESSAGES[reason] ?? `连接测试失败（${reason || "unknown"}）`,
        });
      } else {
        setTestResult({ ok: false, message: errorMessage(caught, "连接测试失败") });
      }
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    const nextErrors = validateModelForm(values, settings.configured);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      return;
    }
    setSaving(true);
    setSavedNotice(false);
    setAuthError(false);
    try {
      const next = await updateModelSettings(buildModelUpdatePayload(values));
      apply(next);
      resetFromSettings(next);
      setTestResult(null);
      setSavedNotice(true);
    } catch (caught) {
      if (isUnauthorized(caught)) {
        setAuthError(true);
      }
      if (caught instanceof ApiClientError && caught.status === 422) {
        setErrors(serverFieldErrors(caught.message));
      } else {
        setErrors({ form: errorMessage(caught, "保存模型设置失败") });
      }
    } finally {
      setSaving(false);
    }
  };

  const handleClear = async () => {
    setSaving(true);
    setAuthError(false);
    try {
      await deleteModelSettings();
      const next = await getModelSettings();
      apply(next);
      resetFromSettings(next);
      setTestResult(null);
      setSavedNotice(false);
      setConfirmClear(false);
      setErrors({});
    } catch (caught) {
      if (isUnauthorized(caught)) {
        setAuthError(true);
      }
      setErrors({ form: errorMessage(caught, "清除模型设置失败") });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      {savedNotice ? <Alert tone="success">已保存，新任务与对话立即生效。</Alert> : null}
      {authError ? (
        <Alert
          tone="danger"
          action={
            <Button variant="secondary" size="sm" onClick={requestOpenAccessTokenDialog}>
              配置访问令牌
            </Button>
          }
        >
          访问令牌无效或未配置，请先配置访问令牌后重试。
        </Alert>
      ) : null}
      {errors.form ? <Alert tone="danger">{errors.form}</Alert> : null}

      <div className="space-y-5 rounded-2xl border border-line bg-surface p-6">
        <ModelConnectionFields
          settings={settings}
          values={values}
          errors={errors}
          showKey={showKey}
          onShowKeyChange={setShowKey}
          onChange={set}
          onProviderChange={handleProviderChange}
        />

        <Disclosure label="高级设置" open={advancedOpen} onOpenChange={setAdvancedOpen}>
          <div className="mt-3 space-y-4 rounded-xl bg-muted/50 p-4">
            <Field label="请求超时（秒）" error={errors.timeout} hint="范围 5–600，默认 120。">
              <input
                type="number"
                min={5}
                max={600}
                value={values.timeoutSeconds}
                onChange={(event) => set("timeoutSeconds", event.target.value)}
                className={inputCls}
              />
            </Field>
            <Field label="最大重试次数" error={errors.retries} hint="范围 0–10，默认 3。">
              <input
                type="number"
                min={0}
                max={10}
                value={values.maxRetries}
                onChange={(event) => set("maxRetries", event.target.value)}
                className={inputCls}
              />
            </Field>
          </div>
        </Disclosure>

        {testResult ? <Alert tone={testResult.ok ? "success" : "danger"}>{testResult.message}</Alert> : null}

        <ModelSettingsActions
          configured={settings.configured}
          busy={busy}
          testing={testing}
          saving={saving}
          confirmClear={confirmClear}
          onRequestClear={() => setConfirmClear(true)}
          onCancelClear={() => setConfirmClear(false)}
          onClear={() => void handleClear()}
          onTest={() => void handleTest()}
          onSave={() => void handleSave()}
        />
      </div>
    </div>
  );
}
