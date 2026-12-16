import type { Monaco } from "@monaco-editor/react";

export const MONACO_THEME = "migration-paper";

/** Warm-paper Monaco theme aligned with styles/theme.css tokens. */
export function defineMigrationMonacoTheme(monaco: Monaco): void {
  monaco.editor.defineTheme(MONACO_THEME, {
    base: "vs",
    inherit: true,
    rules: [
      { token: "comment", foreground: "8A8880", fontStyle: "italic" },
      { token: "keyword", foreground: "1F4D3D", fontStyle: "bold" },
      { token: "string", foreground: "8A4A20" },
      { token: "number", foreground: "9A6B1F" },
      { token: "type.identifier", foreground: "3F6A8A" },
      { token: "delimiter", foreground: "5E5D59" },
    ],
    colors: {
      "editor.background": "#FFFFFF",
      "editor.foreground": "#1F1E1D",
      "editorLineNumber.foreground": "#8A8880",
      "editorLineNumber.activeForeground": "#1F1E1D",
      "editor.lineHighlightBackground": "#F5F4EF",
      "editor.selectionBackground": "#F6E9E3",
      "editor.inactiveSelectionBackground": "#F1F0EA",
      "editorGutter.background": "#FFFFFF",
      "editorCursor.foreground": "#C96442",
      "editorWidget.background": "#FAF9F5",
      "editorWidget.border": "#D2CFC5",
      "scrollbarSlider.background": "#D2CFC5",
      "diffEditor.insertedTextBackground": "#C9E7D2",
      "diffEditor.removedTextBackground": "#F3CEC8",
      "diffEditor.insertedLineBackground": "#E6F4EA",
      "diffEditor.removedLineBackground": "#FBE9E7",
      "diffEditor.border": "#E6E4DC",
      "diffEditor.diagonalFill": "#F1F0EA",
    },
  });
}
