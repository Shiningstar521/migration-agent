import { useEffect, useState } from "react";

/** 与 localStorage 同步的状态（用于侧栏/事件栏折叠状态持久化） */
export function usePersistentState<T>(
  key: string,
  initial: T,
  validate?: (value: unknown) => value is T,
) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = window.localStorage.getItem(key);
      if (raw === null) {
        return initial;
      }
      const parsed: unknown = JSON.parse(raw);
      if (validate && !validate(parsed)) {
        return initial;
      }
      return parsed as T;
    } catch {
      return initial;
    }
  });

  useEffect(() => {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch {
      // 忽略存储失败（隐私模式等）
    }
  }, [key, value]);

  return [value, setValue] as const;
}
