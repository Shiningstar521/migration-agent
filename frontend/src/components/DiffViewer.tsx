import { useEffect, useRef, useState } from "react";
import { DiffEditor } from "@monaco-editor/react";
import { Alert, Button, Segmented } from "antd";

import type { DiffFileView } from "../utils/diff";
import { languageForPath } from "../utils/diff";
import { MONACO_THEME, defineMigrationMonacoTheme } from "../monacoTheme";
import "./DiffViewer.css";

export type DiffMode = "sideBySide" | "inline";

interface DiffViewerProps {
  file: DiffFileView;
  mode: DiffMode;
  onModeChange: (mode: DiffMode) => void;
}

export function DiffViewer({ file, mode, onModeChange }: DiffViewerProps) {
  const [hideUnchanged, setHideUnchanged] = useState(true);
  const modelsRef = useRef<{ original: { dispose: () => void }; modified: { dispose: () => void } } | null>(
    null,
  );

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
      <section className="diff-viewer diff-viewer--fallback" aria-label="差异回退视图">
        <Alert
          type="warning"
          showIcon={false}
          title="无法重建该文件的对比视图"
          description={file.error ?? "差异格式不受支持，以下显示原始 diff 文本。"}
        />
        <pre className="diff-fallback__patch mono">{file.patch}</pre>
      </section>
    );
  }

  return (
    <section className="diff-viewer" aria-label="代码差异视图">
      <div className="diff-viewer__toolbar">
        <span className="diff-viewer__label mono">Monaco diff / read only</span>
        <div className="diff-viewer__controls">
          <Segmented
            size="small"
            value={mode}
            options={[
              { label: "并排视图", value: "sideBySide" },
              { label: "内联视图", value: "inline" },
            ]}
            onChange={(value) => onModeChange(value as DiffMode)}
          />
          <Button
            size="small"
            autoInsertSpace={false}
            aria-pressed={hideUnchanged}
            onClick={() => setHideUnchanged((previous) => !previous)}
          >
            {hideUnchanged ? "展开全部区域" : "折叠未更改区域"}
          </Button>
        </div>
      </div>
      <div className="diff-viewer__canvas">
        <DiffEditor
          height="520px"
          original={file.original}
          modified={file.modified}
          language={languageForPath(file.path)}
          theme={MONACO_THEME}
          beforeMount={defineMigrationMonacoTheme}
          keepCurrentOriginalModel
          keepCurrentModifiedModel
          onMount={(editor) => {
            const model = editor.getModel();
            modelsRef.current = model
              ? { original: model.original, modified: model.modified }
              : null;
          }}
          options={{
            readOnly: true,
            renderSideBySide: mode === "sideBySide",
            automaticLayout: true,
            diffWordWrap: "on",
            hideUnchangedRegions: {
              enabled: hideUnchanged,
              contextLineCount: 3,
              minimumLineCount: 2,
              revealLineCount: 20,
            },
            fontFamily: '"Cascadia Code", "JetBrains Mono", Consolas, monospace',
            fontSize: 13,
            scrollBeyondLastLine: false,
            contextmenu: false,
            minimap: { enabled: false },
            glyphMargin: false,
            folding: false,
          }}
        />
      </div>
    </section>
  );
}
