import type { ModelSettingsUpdateRequest } from "../api/types";

export interface ModelPreset {
  id: string;
  label: string;
  baseUrl: string;
  model: string;
}

export const MODEL_PRESETS: ModelPreset[] = [
  {
    id: "deepseek",
    label: "DeepSeek",
    baseUrl: "https://api.deepseek.com",
    model: "deepseek-flash",
  },
  {
    id: "openai",
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
  },
  {
    id: "qwen",
    label: "通义千问（兼容模式）",
    baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "qwen-plus",
  },
  {
    id: "kimi",
    label: "Kimi",
    baseUrl: "https://api.moonshot.cn/v1",
    model: "moonshot-v1-8k",
  },
  {
    id: "custom",
    label: "自定义（OpenAI 兼容）",
    baseUrl: "",
    model: "",
  },
];

export interface QuickModel {
  label: string;
  provider: string;
  baseUrl: string;
}

/** Shortcut items in the composer model badge; each carries its own base URL. */
export const QUICK_MODELS: QuickModel[] = [
  { label: "deepseek-flash", provider: "deepseek", baseUrl: "https://api.deepseek.com" },
  { label: "deepseek-chat", provider: "deepseek", baseUrl: "https://api.deepseek.com" },
  { label: "gpt-4o-mini", provider: "openai", baseUrl: "https://api.openai.com/v1" },
  { label: "qwen-plus", provider: "qwen", baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1" },
];

export function presetOf(provider: string): ModelPreset {
  return MODEL_PRESETS.find((item) => item.id === provider) ?? MODEL_PRESETS[0];
}

/**
 * Full override payload for a quick switch: sends provider, model AND base_url
 * so changing model never silently reuses the previous provider's endpoint.
 */
export function quickModelPayload(item: QuickModel): ModelSettingsUpdateRequest {
  return {
    provider: item.provider,
    model: item.label,
    base_url: item.baseUrl,
  };
}
