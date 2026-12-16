import { describe, expect, it } from "vitest";

import { validationPassed } from "../../src/lib/validation";

describe("validationPassed", () => {
  it("returns null when validation is missing or has no verdict", () => {
    expect(validationPassed(null)).toBeNull();
    expect(validationPassed(undefined)).toBeNull();
    expect(validationPassed({ stdout: "" })).toBeNull();
  });

  it("prefers explicit passed over returncode", () => {
    expect(validationPassed({ passed: false, returncode: 0 })).toBe(false);
    expect(validationPassed({ passed: true, returncode: 1 })).toBe(true);
  });

  it("falls back to returncode===0", () => {
    expect(validationPassed({ returncode: 0 })).toBe(true);
    expect(validationPassed({ returncode: 2 })).toBe(false);
  });
});
