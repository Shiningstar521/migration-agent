/** Appearance theme preference. "system" follows the OS color scheme. */
export type ThemePreference = "system" | "light" | "dark";

/** Concrete theme after resolving the system preference. */
export type ResolvedTheme = "light" | "dark";

const STORAGE_KEY = "ma.theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

const PREFERENCES: ThemePreference[] = ["system", "light", "dark"];

/** Read the saved preference, falling back to "system" for missing or invalid values. */
export function readThemePreference(): ThemePreference {
  if (typeof window === "undefined") {
    return "system";
  }
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (PREFERENCES.includes(raw as ThemePreference)) {
      return raw as ThemePreference;
    }
  } catch {
    // Storage may be unavailable (private mode / disabled); use the default.
  }
  return "system";
}

/** Persist the preference. Storage failures are non-fatal. */
export function writeThemePreference(value: ThemePreference): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, value);
  } catch {
    // Storage may be unavailable; the in-memory state still applies.
  }
}

/** Whether the OS currently prefers a dark color scheme. */
export function systemPrefersDark(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia(DARK_QUERY).matches;
}

/** Resolve a preference into the concrete theme to apply. */
export function resolveTheme(
  preference: ThemePreference,
  systemDark = systemPrefersDark(),
): ResolvedTheme {
  if (preference === "system") {
    return systemDark ? "dark" : "light";
  }
  return preference;
}

/** Apply the resolved theme to the document root so token overrides take effect. */
export function applyResolvedTheme(theme: ResolvedTheme): void {
  if (typeof document === "undefined") {
    return;
  }
  document.documentElement.classList.toggle("dark", theme === "dark");
}
