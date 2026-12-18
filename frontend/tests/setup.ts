import "@testing-library/jest-dom/vitest";
import { createElement } from "react";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
});

if (!window.matchMedia) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }),
  });
}

if (!globalThis.ResizeObserver) {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  globalThis.ResizeObserver = ResizeObserverStub;
}

if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = vi.fn();
}

if (!Element.prototype.hasPointerCapture) {
  Element.prototype.hasPointerCapture = () => false;
}
if (!Element.prototype.setPointerCapture) {
  Element.prototype.setPointerCapture = () => undefined;
}
if (!Element.prototype.releasePointerCapture) {
  Element.prototype.releasePointerCapture = () => undefined;
}

// Monaco is replaced with a lightweight DOM stub in unit tests (jsdom has no
// canvas/worker support); E2E covers the real editor.
vi.mock("../src/monaco", () => ({}));
vi.mock("@monaco-editor/react", () => ({
  DiffEditor: (props: {
    original: string;
    modified: string;
    options?: { renderSideBySide?: boolean; hideUnchangedRegions?: { enabled?: boolean } };
    theme?: string;
  }) =>
    createElement(
      "section",
      {
        "data-testid": "monaco-diff",
        "data-mode": props.options?.renderSideBySide ? "split" : "inline",
        "data-collapse": String(Boolean(props.options?.hideUnchangedRegions?.enabled)),
        "data-theme": props.theme,
      },
      createElement("pre", { "data-testid": "monaco-original" }, props.original),
      createElement("pre", { "data-testid": "monaco-modified" }, props.modified),
    ),
  loader: { config: vi.fn(), init: vi.fn() },
}));
