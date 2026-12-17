import { useCallback, useEffect, useRef } from "react";
import type {
  CSSProperties,
  KeyboardEvent as ReactKeyboardEvent,
  PointerEvent as ReactPointerEvent,
} from "react";

import { usePersistentState } from "./usePersistentState";

export interface ResizablePanelOptions {
  storageKey: string;
  defaultWidth: number;
  minWidth: number;
  maxWidth: number;
  /** Which edge the drag handle sits on: "end" for a left panel, "start" for a right panel. */
  handleEdge: "start" | "end";
}

const KEYBOARD_RESIZE_STEP = 16;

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
  const [storedWidth, setWidth] = usePersistentState(
    storageKey,
    defaultWidth,
    (value): value is number => typeof value === "number" && Number.isFinite(value),
  );
  const width = clamp(storedWidth, minWidth, maxWidth);
  const dragRef = useRef<{ startX: number; startWidth: number; id: number } | null>(null);

  const endDrag = useCallback(() => {
    dragRef.current = null;
    document.body.classList.remove("is-resizing");
  }, []);

  useEffect(() => {
    window.addEventListener("blur", endDrag);
    return () => {
      window.removeEventListener("blur", endDrag);
      document.body.classList.remove("is-resizing");
    };
  }, [endDrag]);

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

  const onPointerUp = useCallback(
    (event: ReactPointerEvent<HTMLElement>) => {
      const drag = dragRef.current;
      if (!drag || drag.id !== event.pointerId) return;
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
      endDrag();
    },
    [endDrag],
  );

  const reset = useCallback(() => setWidth(defaultWidth), [defaultWidth, setWidth]);

  const onKeyDown = useCallback(
    (event: ReactKeyboardEvent<HTMLElement>) => {
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        const direction = event.key === "ArrowRight" ? 1 : -1;
        const signed = handleEdge === "end" ? direction : -direction;
        setWidth(clamp(width + signed * KEYBOARD_RESIZE_STEP, minWidth, maxWidth));
      } else if (event.key === "Home") {
        event.preventDefault();
        setWidth(minWidth);
      } else if (event.key === "End") {
        event.preventDefault();
        setWidth(maxWidth);
      } else if (event.key === "Enter") {
        event.preventDefault();
        reset();
      }
    },
    [handleEdge, maxWidth, minWidth, reset, setWidth, width],
  );

  const panelStyle = { "--panel-w": `${width}px` } as CSSProperties;

  return {
    width,
    panelStyle,
    handleProps: {
      role: "separator" as const,
      "aria-orientation": "vertical" as const,
      "aria-valuemin": minWidth,
      "aria-valuemax": maxWidth,
      "aria-valuenow": width,
      tabIndex: 0,
      onPointerDown,
      onPointerMove,
      onPointerUp,
      onPointerCancel: onPointerUp,
      onKeyDown,
    },
    reset,
  };
}
