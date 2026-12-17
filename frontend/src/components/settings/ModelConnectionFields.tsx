import { ChevronDown, Eye, EyeOff } from "lucide-react";

import type { ModelSettings } from "../../api/types";
import { cn } from "../../lib/cn";
import { MODEL_PRESETS } from "../../lib/modelPresets";
import { keyHintForSettings, keyPlaceholderForSettings, type ModelFormValues } from "../../lib/modelSettingsForm";
import { Field, inputCls, selectCls } from "../ui";

export interface ModelConnectionFieldsProps {
  settings: ModelSettings;
  values: ModelFormValues;
  errors: Record<string, string>;
  showKey: boolean;
  onShowKeyChange: (next: boolean) => void;
  onChange: <K extends keyof ModelFormValues>(key: K, value: ModelFormValues[K]) => void;
  onProviderChange: (provider: string) => void;
}

export function ModelConnectionFields({
  settings,
  values,
  errors,
  showKey,
  onShowKeyChange,
  onChange,
  onProviderChange,
}: ModelConnectionFieldsProps) {
  return (
    <>
      <Field
        label="供应商预设"
        htmlFor="model-provider-preset"
        hint="仅用于自动填入 Base URL 与默认模型，最终以填写的值为准。"
      >
        <div className="relative">
          <select
            id="model-provider-preset"
            value={values.provider}
            onChange={(event) => onProviderChange(event.target.value)}
            className={selectCls}
          >
            {MODEL_PRESETS.map((preset) => (
              <option key={preset.id} value={preset.id}>
                {preset.label}
              </option>
            ))}
          </select>
          <ChevronDown
            size={16}
            className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-ink3"
          />
        </div>
      </Field>

      <Field
        label="API Key"
        required={!settings.configured}
        error={errors.apiKey}
        htmlFor="model-api-key"
        hint={keyHintForSettings(settings)}
      >
        <div className="relative">
          <input
            id="model-api-key"
            type={showKey ? "text" : "password"}
            value={values.apiKey}
            onChange={(event) => onChange("apiKey", event.target.value)}
            placeholder={keyPlaceholderForSettings(settings)}
            className={cn(inputCls, "pr-10")}
            autoComplete="off"
          />
          <button
            type="button"
            onClick={() => onShowKeyChange(!showKey)}
            aria-label={showKey ? "隐藏 API Key" : "显示 API Key"}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-ink3 hover:bg-muted hover:text-ink"
          >
            {showKey ? <EyeOff size={15} /> : <Eye size={15} />}
          </button>
        </div>
      </Field>

      <Field label="模型名称" required error={errors.model}>
        <input
          value={values.modelName}
          onChange={(event) => onChange("modelName", event.target.value)}
          placeholder="deepseek-flash"
          className={inputCls}
        />
      </Field>

      <Field
        label="Base URL"
        required
        error={errors.baseUrl}
        hint="仅允许 https://；本机 localhost / 127.0.0.1 / ::1 可用 http://；不能包含用户名密码。"
      >
        <input
          value={values.baseUrl}
          onChange={(event) => onChange("baseUrl", event.target.value)}
          placeholder="https://api.deepseek.com"
          className={inputCls}
        />
      </Field>
    </>
  );
}
