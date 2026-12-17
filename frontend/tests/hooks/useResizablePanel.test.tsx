import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useResizablePanel } from "../../src/hooks/useResizablePanel";

function pointerEvent(
  overrides: Partial<{
    button: number;
    pointerId: number;
    clientX: number;
    currentTarget: HTMLElement;
  }> = {},
) {
  const currentTarget = overrides.currentTarget ?? {
    setPointerCapture: () => undefined,
    hasPointerCapture: () => false,
    releasePointerCapture: () => undefined,
  };
  return {
    button: overrides.button ?? 0,
    pointerId: overrides.pointerId ?? 1,
    clientX: overrides.clientX ?? 0,
    currentTarget,
    preventDefault: () => undefined,
  };
}

describe("useResizablePanel", () => {
  beforeEach(() => window.localStorage.clear());

  const options = {
    storageKey: "ma.test.width",
    defaultWidth: 260,
    minWidth: 200,
    maxWidth: 420,
  } as const;

  it("grows an end-edge panel when dragging right and clamps to bounds", () => {
    const { result } = renderHook(() =>
      useResizablePanel({ ...options, handleEdge: "end" }),
    );
    expect(result.current.width).toBe(260);

    act(() => result.current.handleProps.onPointerDown(pointerEvent({ clientX: 100 }) as never));
    act(() => result.current.handleProps.onPointerMove(pointerEvent({ clientX: 150 }) as never));
    expect(result.current.width).toBe(310);

    act(() => result.current.handleProps.onPointerMove(pointerEvent({ clientX: 999 }) as never));
    expect(result.current.width).toBe(420);
  });

  it("grows a start-edge (right) panel when dragging left", () => {
    const { result } = renderHook(() =>
      useResizablePanel({ ...options, handleEdge: "start" }),
    );
    act(() => result.current.handleProps.onPointerDown(pointerEvent({ clientX: 500 }) as never));
    act(() => result.current.handleProps.onPointerMove(pointerEvent({ clientX: 450 }) as never));
    expect(result.current.width).toBe(310);
  });

  it("ignores non-primary buttons and stops after pointer up", () => {
    const { result } = renderHook(() =>
      useResizablePanel({ ...options, handleEdge: "end" }),
    );
    act(() =>
      result.current.handleProps.onPointerDown(pointerEvent({ button: 2, clientX: 100 }) as never),
    );
    act(() => result.current.handleProps.onPointerMove(pointerEvent({ clientX: 200 }) as never));
    expect(result.current.width).toBe(260);

    act(() => result.current.handleProps.onPointerDown(pointerEvent({ clientX: 100 }) as never));
    act(() => result.current.handleProps.onPointerUp(pointerEvent({ clientX: 140 }) as never));
    act(() => result.current.handleProps.onPointerMove(pointerEvent({ clientX: 300 }) as never));
    expect(result.current.width).toBe(260);
  });

  it("reset restores default width", () => {
    const { result } = renderHook(() =>
      useResizablePanel({ ...options, handleEdge: "end" }),
    );
    act(() => result.current.handleProps.onPointerDown(pointerEvent({ clientX: 100 }) as never));
    act(() => result.current.handleProps.onPointerMove(pointerEvent({ clientX: 180 }) as never));
    expect(result.current.width).toBe(340);
    act(() => result.current.reset());
    expect(result.current.width).toBe(260);
  });

  it("exposes width only as a CSS variable", () => {
    const { result } = renderHook(() =>
      useResizablePanel({ ...options, handleEdge: "end" }),
    );
    expect(result.current.panelStyle).toEqual({ "--panel-w": "260px" });
  });
});
