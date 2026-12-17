import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { getModelSettings } from "../api/endpoints";
import type { ModelSettings } from "../api/types";
import { errorMessage } from "../lib/api";

export type ModelSettingsStatus = "loading" | "ready" | "error";

export interface ModelSettingsContextValue {
  status: ModelSettingsStatus;
  settings: ModelSettings | null;
  configured: boolean;
  modelName: string;
  error: string | null;
  refresh: () => Promise<ModelSettings | null>;
  apply: (settings: ModelSettings) => void;
}

const REFRESH_THROTTLE_MS = 10_000;

const ModelSettingsContext = createContext<ModelSettingsContextValue | null>(null);

export function ModelSettingsProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<ModelSettingsStatus>("loading");
  const [settings, setSettings] = useState<ModelSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lastLoadedRef = useRef(0);
  const aliveRef = useRef(true);
  const requestSeqRef = useRef(0);

  const load = useCallback(async (force: boolean): Promise<ModelSettings | null> => {
    if (!force && Date.now() - lastLoadedRef.current < REFRESH_THROTTLE_MS) {
      return null;
    }
    const seq = requestSeqRef.current + 1;
    requestSeqRef.current = seq;
    setStatus((prev) => (prev === "ready" ? prev : "loading"));
    try {
      const next = await getModelSettings();
      if (!aliveRef.current || seq !== requestSeqRef.current) {
        return next;
      }
      lastLoadedRef.current = Date.now();
      setSettings(next);
      setError(null);
      setStatus("ready");
      return next;
    } catch (caught) {
      if (aliveRef.current && seq === requestSeqRef.current) {
        setError(errorMessage(caught, "加载模型设置失败"));
        setStatus("error");
      }
      return null;
    }
  }, []);

  useEffect(() => {
    aliveRef.current = true;
    void load(true);
    const maybeReload = () => {
      if (document.visibilityState === "visible") {
        void load(false);
      }
    };
    window.addEventListener("focus", maybeReload);
    document.addEventListener("visibilitychange", maybeReload);
    return () => {
      aliveRef.current = false;
      window.removeEventListener("focus", maybeReload);
      document.removeEventListener("visibilitychange", maybeReload);
    };
  }, [load]);

  const refresh = useCallback(async () => load(true), [load]);

  const apply = useCallback((next: ModelSettings) => {
    requestSeqRef.current += 1;
    lastLoadedRef.current = Date.now();
    setSettings(next);
    setError(null);
    setStatus("ready");
  }, []);

  const value = useMemo<ModelSettingsContextValue>(
    () => ({
      status,
      settings,
      configured: settings?.configured ?? false,
      modelName: settings?.model ?? "",
      error,
      refresh,
      apply,
    }),
    [status, settings, error, refresh, apply],
  );

  return <ModelSettingsContext.Provider value={value}>{children}</ModelSettingsContext.Provider>;
}

export function useModelSettings(): ModelSettingsContextValue {
  const value = useContext(ModelSettingsContext);
  if (!value) {
    throw new Error("useModelSettings must be used within ModelSettingsProvider");
  }
  return value;
}
