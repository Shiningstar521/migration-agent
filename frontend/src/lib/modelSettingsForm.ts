import type { ModelSettings, ModelSettingsUpdateRequest } from "../api/types";

export interface ModelFormValues {
  provider: string;
  baseUrl: string;
  modelName: string;
  apiKey: string;
  timeoutSeconds: string;
  maxRetries: string;
}

export const TEST_REASON_MESSAGES: Record<string, string> = {
  invalid_key: "API Key 无效或已过期",
  model_not_found: "模型不存在或无权访问",
  unreachable: "无法连接到 Base URL",
  timeout: "连接超时",
  invalid_url: "Base URL 不合法",
};

export function validateBaseUrl(raw: string): string | null {
  const url = raw.trim();
  if (!url) {
    return "请填写 Base URL";
  }
  if (url.length > 512) {
    return "Base URL 长度不能超过 512";
  }
  if (/\s/.test(url) || url.includes("?") || url.includes("#")) {
    return "Base URL 不能包含空白、查询参数或片段";
  }
  if (/^[a-z][a-z0-9+.-]*:\/\/[^/]*@/i.test(url)) {
    return "Base URL 不能包含用户名或密码";
  }
  if (!/^https:\/\//i.test(url)) {
    const isLocalHttp = /^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?(\/|$)/i.test(url);
    if (!isLocalHttp) {
      return "Base URL 必须使用 https://（仅本机 localhost/127.0.0.1/::1 可用 http://）";
    }
  }
  return null;
}

export function validateModelForm(
  values: ModelFormValues,
  configured: boolean,
): Record<string, string> {
  const next: Record<string, string> = {};
  const urlError = validateBaseUrl(values.baseUrl);
  if (urlError) {
    next.baseUrl = urlError;
  }
  const name = values.modelName.trim();
  if (!name) {
    next.model = "请填写模型名称";
  } else if (!/^[A-Za-z0-9][A-Za-z0-9._/:@-]*$/.test(name) || name.length > 128) {
    next.model = "模型名称仅允许字母、数字及 . _ / : @ -，且不超过 128 个字符";
  }
  const key = values.apiKey.trim();
  if (key) {
    if (key.length > 512 || /\s/.test(key)) {
      next.apiKey = "API Key 不能包含空白字符，且长度不超过 512";
    }
  } else if (!configured) {
    next.apiKey = "首次配置必须填写 API Key";
  }
  const timeout = Number(values.timeoutSeconds);
  if (!Number.isFinite(timeout) || timeout < 5 || timeout > 600) {
    next.timeout = "请求超时需在 5–600 秒之间";
  }
  const retries = Number(values.maxRetries);
  if (!Number.isInteger(retries) || retries < 0 || retries > 10) {
    next.retries = "最大重试次数需为 0–10 的整数";
  }
  return next;
}

export function buildModelUpdatePayload(
  values: ModelFormValues,
): ModelSettingsUpdateRequest {
  const payload: ModelSettingsUpdateRequest = {
    provider: values.provider,
    base_url: values.baseUrl.trim().replace(/\/+$/, ""),
    model: values.modelName.trim(),
    timeout_seconds: Number(values.timeoutSeconds),
    max_retries: Number(values.maxRetries),
  };
  if (values.apiKey.trim()) {
    payload.api_key = values.apiKey.trim();
  }
  return payload;
}

export function serverFieldErrors(message: string): Record<string, string> {
  const lower = message.toLowerCase();
  if (lower.includes("base_url") || lower.includes("base url")) {
    return { baseUrl: "Base URL 不合法，请检查格式" };
  }
  if (lower.includes("api_key") || lower.includes("api key")) {
    return { apiKey: "API Key 不合法，请检查后重试" };
  }
  if (lower.includes("provider")) {
    return { form: "供应商预设不合法" };
  }
  if (lower.includes("timeout")) {
    return { timeout: "请求超时需在 5–600 秒之间" };
  }
  if (lower.includes("retr")) {
    return { retries: "最大重试次数需为 0–10 的整数" };
  }
  if (lower.includes("model")) {
    return { model: "模型名称不合法，请检查后重试" };
  }
  return { form: message };
}

export function keyHintForSettings(settings: ModelSettings): string {
  if (settings.source === "env") {
    return "当前 Key 来自环境变量（****），页面保存后以页面设置为准。";
  }
  if (settings.configured && settings.apiKeyHint) {
    return `当前已保存：${settings.apiKeyHint}，留空表示不修改。`;
  }
  return "输入你从模型平台申请的 API Key，保存后仅显示前 3 位与末 4 位掩码（如 sk-…a1b2）。";
}

export function keyPlaceholderForSettings(settings: ModelSettings): string {
  if (!settings.configured) {
    return "sk-...";
  }
  return settings.source === "env"
    ? "**** · 留空表示沿用环境变量 Key"
    : `${settings.apiKeyHint} · 留空表示不修改`;
}
