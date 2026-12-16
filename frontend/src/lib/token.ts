import { useSyncExternalStore } from "react";

const TOKEN_KEY = "migration-agent-token";
const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of listeners) {
    listener();
  }
}

export function getToken(): string | null {
  try {
    const value = sessionStorage.getItem(TOKEN_KEY);
    const trimmed = value?.trim();
    return trimmed ? trimmed : null;
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    const trimmed = token?.trim();
    if (!trimmed) {
      sessionStorage.removeItem(TOKEN_KEY);
    } else {
      sessionStorage.setItem(TOKEN_KEY, trimmed);
    }
  } catch {
    // Storage can be unavailable in restricted browser contexts.
  }
  notify();
}

export function clearToken(): void {
  setToken(null);
}

export function hasToken(): boolean {
  return getToken() !== null;
}

export function subscribeToken(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Reactive token presence for headers/dialogs. */
export function useAccessToken(): { configured: boolean; token: string | null } {
  const token = useSyncExternalStore(subscribeToken, getToken, () => null);
  return { configured: token !== null, token };
}

export { TOKEN_KEY };

export const OPEN_TOKEN_DIALOG_EVENT = "ma:open-token-dialog";

/** Ask the workspace layout to open the access token dialog (e.g. after 401). */
export function requestOpenAccessTokenDialog(): void {
  window.dispatchEvent(new CustomEvent(OPEN_TOKEN_DIALOG_EVENT));
}
