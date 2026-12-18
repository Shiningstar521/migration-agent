import { useEffect, useRef } from "react";
import { DiffEditor } from "@monaco-editor/react";
import { AlertTriangle } from "lucide-react";

import "../../monaco";
import type { ReviewFileView } from "../../api/types";
import { languageForPath } from "../../lib/reviewBuild";
import {
  DIFF_VIEWER_HEIGHT,
  MONACO_FONT_SIZE,
  MONACO_LINE_HEIGHT,
  MONACO_THEME,
  MONACO_THEME_DARK,
  defineMigrationDarkTheme,
  defineMigrationMonacoTheme,
} from "../../monacoTheme";
import { useTheme } from "../../providers/ThemeProvider";
import { Alert } from "../ui";

type Disposable = { dispose: () => void };

export function DiffViewer({
  file,
  mode,
  collapseUnchanged,
  wrap = false,
}: {
  file: ReviewFileView;
  mode: "split" | "inline";
  collapseUnchanged: boolean;
  wrap?: boolean;
}) {
  const modelsRef = useRef<{ original: Disposable; modified: Disposable } | null>(null);
  const { resolved } = useTheme();

  useEffect(
    () => () => {
      const models = modelsRef.current;
      modelsRef.current = null;
      if (!models) {
        return;
      }
      window.setTimeout(() => {
        models.original.dispose();
        models.modified.dispose();
      }, 0);
    },
    [],
  );

  if (file.modified === null) {
    return (
      <section aria-label="差异回退视图" className="space-y-3 rounded-xl border border-line bg-surface p-4">
        <Alert tone="warning">
          <span className="flex items-start gap-2">
            <AlertTriangle size={15} className="mt-0.5 shrink-0" />
            <span>
              无法重建该文件的对比视图{file.error ? `：${file.error}` : ""}，以下显示原始 diff 文本。
            </span>
          </span>
        </Alert>
        <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-line bg-muted p-3 font-mono text-[12px] leading-5 text-ink2">
          {file.patch}
        </pre>
      </section>
    );
  }

  return (
    <section aria-label="代码差异视图" className="overflow-hidden rounded-xl border border-line bg-surface">
      <div className="border-b border-line px-3 py-1.5 text-[11px] text-ink3">
        Monaco diff · 只读
      </div>
      <DiffEditor
        height={DIFF_VIEWER_HEIGHT}
        original={file.original}
        modified={file.modified}
        language={languageForPath(file.path)}
        theme={resolved === "dark" ? MONACO_THEME_DARK : MONACO_THEME}
        beforeMount={(monaco) => {
          defineMigrationMonacoTheme(monaco);
          defineMigrationDarkTheme(monaco);
        }}
        keepCurrentOriginalModel
        keepCurrentModifiedModel
        onMount={(editor) => {
          const model = editor.getModel();
          modelsRef.current = model ? { original: model.original, modified: model.modified } : null;
        }}
        options={{
          readOnly: true,
          originalEditable: false,
          renderSideBySide: mode === "split",
          automaticLayout: true,
          diffWordWrap: wrap ? "on" : "off",
          hideUnchangedRegions: {
            enabled: collapseUnchanged,
            contextLineCount: 3,
            minimumLineCount: 2,
            revealLineCount: 20,
          },
          fontFamily: '"JetBrains Mono", "Cascadia Code", ui-monospace, Consolas, monospace',
          fontSize: MONACO_FONT_SIZE,
          lineHeight: MONACO_LINE_HEIGHT,
          fontLigatures: false,
          scrollBeyondLastLine: false,
          contextmenu: false,
          minimap: { enabled: false },
          renderOverviewRuler: false,
          glyphMargin: false,
          folding: false,
        }}
      />
    </section>
  );
}
