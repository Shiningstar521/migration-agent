import type { Monaco } from "@monaco-editor/react";

export const MONACO_THEME = "migration-paper";

export function defineMigrationMonacoTheme(monaco: Monaco): void {
  monaco.editor.defineTheme(MONACO_THEME, {
    base: "vs",
    inherit: true,
    rules: [
      { token: "comment", foreground: "6b6a60", fontStyle: "italic" },
      { token: "keyword", foreground: "1f4d3d", fontStyle: "bold" },
      { token: "string", foreground: "8a4a20" },
      { token: "number", foreground: "7d5a18" },
      { token: "type.identifier", foreground: "3f5d6b" },
      { token: "delimiter", foreground: "5c5d55" },
    ],
    colors: {
      "editor.background": "#fcfcfa",
      "editor.foreground": "#1b1c18",
      "editorLineNumber.foreground": "#8b887d",
      "editorLineNumber.activeForeground": "#1b1c18",
      "editor.lineHighlightBackground": "#f3f1e9",
      "editor.selectionBackground": "#dbe7de",
      "editor.inactiveSelectionBackground": "#e7eee8",
      "editorGutter.background": "#fcfcfa",
      "editorCursor.foreground": "#1f4d3d",
      "editorWidget.background": "#fbfaf6",
      "editorWidget.border": "#d7d2c5",
      "scrollbarSlider.background": "#d8d2c4",
      "diffEditor.insertedTextBackground": "#d8eadf",
      "diffEditor.removedTextBackground": "#f2d9d2",
      "diffEditor.insertedLineBackground": "#e4efe7",
      "diffEditor.removedLineBackground": "#f5e3de",
      "diffEditor.border": "#d7d2c5",
      "diffEditor.diagonalFill": "#eeeae0",
    },
  });
}
