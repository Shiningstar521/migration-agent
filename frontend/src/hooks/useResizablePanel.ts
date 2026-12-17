import { useCallback, useRef } from "react";
import type { CSSProperties, PointerEvent as ReactPointerEvent } from "react";

import { usePersistentState } from "./usePersistentState";

export interface ResizablePanelOptions {
  storageKey: string;
  defaultWidth: number;
  minWidth: number;
  maxWidth: number;
  /** Which edge the drag handle sits on: "end" for a left panel, "start" for a right panel. */
  handleEdge: "start" | "end";
}

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

/**
 * Drag-to-resize width for a side panel, persisted in localStorage.
 * Returns a CSS variable style to spread on the panel and pointer handlers for the handle.
 * Width is exposed only as a CSS custom property (no inline colors/magic numbers).
 */
export function useResizablePanel({
  storageKey,
  defaultWidth,
  minWidth,
  maxWidth,
  handleEdge,
}: ResizablePanelOptions) {
  const [width, setWidth] = usePersistentState(storageKey, defaultWidth);
  const dragRef = useRef<{ startX: number; startWidth: number; id: number } | null>(null);

  const onPointerDown = useCallback(
    (event: ReactPointerEvent<HTMLElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      const target = event.currentTarget;
      target.setPointerCapture(event.pointerId);
      dragRef.current = { startX: event.clientX, startWidth: width, id: event.pointerId };
      document.body.classList.add("is-resizing");
    },
    [width],
  );

  const onPointerMove = useCallback(
    (event: ReactPointerEvent<HTMLElement>) => {
      const drag = dragRef.current;
      if (!drag || drag.id !== event.pointerId) return;
      const delta = event.clientX - drag.startX;
      const signed = handleEdge === "end" ? delta : -delta;
      setWidth(clamp(drag.startWidth + signed, minWidth, maxWidth));
    },
    [handleEdge, minWidth, maxWidth, setWidth],
  );

  const onPointerUp = useCallback((event: ReactPointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.id !== event.pointerId) return;
    dragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    document.body.classList.remove("is-resizing");
  }, []);

  const reset = useCallback(() => setWidth(defaultWidth), [defaultWidth, setWidth]);

  const panelStyle = { "--panel-w": `${width}px` } as CSSProperties;

  return {
    width,
    panelStyle,
    handleProps: {
      onPointerDown,
      onPointerMove,
      onPointerUp,
      onPointerCancel: onPointerUp,
    },
    reset,
  };
}
