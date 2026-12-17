import { afterEach, describe, expect, it } from "vitest";

import {
  applyResolvedTheme,
  readThemePreference,
  resolveTheme,
  writeThemePreference,
} from "../../src/lib/theme";

describe("theme preference", () => {
  afterEach(() => {
    window.localStorage.clear();
    document.documentElement.classList.remove("dark");
  });

  it("defaults to system when nothing is stored", () => {
    expect(readThemePreference()).toBe("system");
  });

  it("round-trips a valid stored preference", () => {
    writeThemePreference("dark");
    expect(readThemePreference()).toBe("dark");
    writeThemePreference("light");
    expect(readThemePreference()).toBe("light");
  });

  it("falls back to system for an invalid stored value", () => {
    window.localStorage.setItem("ma.theme", "neon");
    expect(readThemePreference()).toBe("system");
  });

  it("resolves system against the OS preference", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
  });

  it("resolves explicit preferences regardless of the OS", () => {
    expect(resolveTheme("dark", false)).toBe("dark");
    expect(resolveTheme("light", true)).toBe("light");
  });

  it("toggles the dark class on the document root", () => {
    applyResolvedTheme("dark");
    expect(document.documentElement).toHaveClass("dark");
    applyResolvedTheme("light");
    expect(document.documentElement).not.toHaveClass("dark");
  });
});
