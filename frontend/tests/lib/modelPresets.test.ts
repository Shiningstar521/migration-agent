import { describe, expect, it } from "vitest";

import { MODEL_PRESETS, QUICK_MODELS, presetOf, quickModelPayload } from "../../src/lib/modelPresets";

describe("modelPresets", () => {
  it("returns provider, model and base_url for quick switches", () => {
    expect(quickModelPayload(QUICK_MODELS[2])).toEqual({
      provider: "openai",
      model: "gpt-4o-mini",
      base_url: "https://api.openai.com/v1",
    });
    for (const item of QUICK_MODELS) {
      const payload = quickModelPayload(item);
      expect(payload.base_url).toBe(item.baseUrl);
      expect(payload.model).toBe(item.label);
      expect(payload.provider).toBe(item.provider);
    }
  });

  it("falls back to DeepSeek for unknown provider ids", () => {
    expect(presetOf("unknown").id).toBe("deepseek");
    expect(MODEL_PRESETS.map((item) => item.id)).toContain("custom");
  });
});
