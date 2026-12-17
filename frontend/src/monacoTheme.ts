import type { Monaco } from "@monaco-editor/react";

export const MONACO_THEME = "migration-paper";
export const MONACO_THEME_DARK = "migration-paper-dark";
export const DIFF_VIEWER_HEIGHT = "520px";
export const MONACO_FONT_SIZE = 13;
export const MONACO_LINE_HEIGHT = 20;

/** Dusk-navy Monaco theme aligned with styles/theme.css tokens. */
export function defineMigrationMonacoTheme(monaco: Monaco): void {
  monaco.editor.defineTheme(MONACO_THEME, {
    base: "vs",
    inherit: true,
    rules: [
      { token: "comment", foreground: "8796A8", fontStyle: "italic" },
      { token: "keyword", foreground: "A67C00", fontStyle: "bold" },
      { token: "string", foreground: "166534" },
      { token: "number", foreground: "1D4ED8" },
      { token: "type.identifier", foreground: "1D4ED8" },
      { token: "delimiter", foreground: "4C5C73" },
    ],
    colors: {
      "editor.background": "#FFFFFF",
      "editor.foreground": "#152238",
      "editorLineNumber.foreground": "#8796A8",
      "editorLineNumber.activeForeground": "#152238",
      "editor.lineHighlightBackground": "#F1F4F8",
      "editor.selectionBackground": "#F7F0D9",
      "editor.inactiveSelectionBackground": "#F1F4F8",
      "editorGutter.background": "#FFFFFF",
      "editorCursor.foreground": "#A67C00",
      "editorWidget.background": "#F7F8FA",
      "editorWidget.border": "#C5D0DE",
      "scrollbarSlider.background": "#C5D0DE",
      "diffEditor.insertedTextBackground": "#C9EAD4",
      "diffEditor.removedTextBackground": "#F6D2CF",
      "diffEditor.insertedLineBackground": "#E4F3EA",
      "diffEditor.removedLineBackground": "#FAE9E7",
      "diffEditor.border": "#DDE4ED",
      "diffEditor.diagonalFill": "#F1F4F8",
    },
  });
}

/** Dark counterpart using the same dusk-navy palette as theme.css. */
export function defineMigrationDarkTheme(monaco: Monaco): void {
  monaco.editor.defineTheme(MONACO_THEME_DARK, {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "comment", foreground: "8090A5", fontStyle: "italic" },
      { token: "keyword", foreground: "E8C766", fontStyle: "bold" },
      { token: "string", foreground: "6EE7A0" },
      { token: "number", foreground: "7C9FF0" },
      { token: "type.identifier", foreground: "7C9FF0" },
      { token: "delimiter", foreground: "B2C0D2" },
    ],
    colors: {
      "editor.background": "#1C2A3E",
      "editor.foreground": "#EAF0F8",
      "editorLineNumber.foreground": "#8090A5",
      "editorLineNumber.activeForeground": "#EAF0F8",
      "editor.lineHighlightBackground": "#243449",
      "editor.selectionBackground": "#353017",
      "editor.inactiveSelectionBackground": "#243449",
      "editorGutter.background": "#1C2A3E",
      "editorCursor.foreground": "#E8C766",
      "editorWidget.background": "#162133",
      "editorWidget.border": "#42556F",
      "scrollbarSlider.background": "#42556F",
      "diffEditor.insertedTextBackground": "#173328",
      "diffEditor.removedTextBackground": "#3E1F22",
      "diffEditor.insertedLineBackground": "#173328",
      "diffEditor.removedLineBackground": "#3E1F22",
      "diffEditor.border": "#2C3D54",
      "diffEditor.diagonalFill": "#243449",
    },
  });
}
