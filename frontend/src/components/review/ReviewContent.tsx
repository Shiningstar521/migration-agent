import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Columns2,
  Download,
  Eye,
  EyeOff,
  FileSearch,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";

import type { ArtifactModel } from "../../api/types";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { useReviewData } from "../../hooks/useReviewData";
import { errorMessage } from "../../lib/api";
import { artifactFilename, downloadArtifact } from "../../lib/download";
import { shortId } from "../../lib/format";
import { validationPassed } from "../../lib/validation";
import { Alert, Badge, Button, Segmented, Spinner, StatusTag } from "../ui";
import { ArtifactList } from "./ArtifactList";
import { ReviewFileList } from "./ReviewFileList";
import { ValidationPanel } from "./ValidationPanel";

const DiffViewer = lazy(() => import("./DiffViewer").then((module) => ({ default: module.DiffViewer })));

export function ReviewContent({
  runId,
  onClose,
  closeLabel,
  variant = "overlay",
}: {
  runId: string;
  onClose: () => void;
  closeLabel?: string;
  variant?: "overlay" | "page";
}) {
  const isNarrow = useMediaQuery("(max-width: 1023px)");
  const { data, loading, error, reload } = useReviewData(runId);
  const [selectedPath, setSelectedPath] = useState("");
  const [mode, setMode] = useState<"split" | "inline">("split");
  const [collapse, setCollapse] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [downloadingKind, setDownloadingKind] = useState<string | null>(null);

  useEffect(() => {
    setSelectedPath("");
    setCollapse(false);
    setExportError(null);
  }, [runId]);

  useEffect(() => {
    if (isNarrow) {
      setMode("inline");
    }
  }, [isNarrow]);

  useEffect(() => {
    if (!data) {
      return;
    }
    if (!data.files.some((file) => file.path === selectedPath)) {
      setSelectedPath(data.files[0]?.path ?? "");
    }
  }, [data, selectedPath]);

  const stats = useMemo(() => {
    const map = new Map<string, { additions: number; deletions: number }>();
    for (const file of data?.summary.changed_files ?? []) {
      map.set(file.path, { additions: file.additions, deletions: file.deletions });
    }
    return map;
  }, [data]);

  const runDownload = async (kind: string, filename: string) => {
    setDownloadingKind(kind);
    setExportError(null);
    try {
      await downloadArtifact(runId, kind, filename);
    } catch (caught) {
      setExportError(errorMessage(caught, "下载产物失败"));
    } finally {
      setDownloadingKind(null);
    }
  };

  const handleArtifact = (artifact: ArtifactModel) => {
    void runDownload(artifact.kind, artifactFilename(artifact));
  };

  const summary = data?.summary;
  const files = data?.files ?? [];
  const selected = files.find((file) => file.path === selectedPath) ?? files[0];
  const selectedStats = selected ? stats.get(selected.path) : undefined;
  const validation = data?.validation ?? null;
  const passed = validationPassed(validation);

  return (
    <div className="flex h-full w-full min-w-0 flex-col overflow-hidden bg-bg text-ink">
      <header className="flex min-h-[56px] shrink-0 flex-wrap items-center justify-between gap-2 border-b border-line bg-surface px-4 py-2 sm:px-5">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <FileSearch size={17} className="shrink-0 text-accent" />
          <h2 className="text-[15px] font-semibold text-ink">结果审查</h2>
          {summary ? <StatusTag status={summary.status} /> : null}
          {passed === null ? null : (
            <Badge tone={passed ? "success" : "danger"}>
              {passed ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
              {passed ? "验收通过" : "验收未通过"}
            </Badge>
          )}
          {summary ? (
            <Badge
              tone={summary.source_unchanged === false ? "danger" : "neutral"}
              className="hidden sm:inline-flex"
            >
              <ShieldCheck size={12} className={summary.source_unchanged === false ? "text-danger" : "text-success"} />
              {summary.source_unchanged === false
                ? "源仓库可能已变更"
                : summary.source_unchanged === null
                  ? "源仓库状态未知"
                  : "源仓库未改变"}
            </Badge>
          ) : null}
          <span className="hidden truncate font-mono text-[11px] text-ink3 md:inline">{shortId(runId)}</span>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button
            variant="primary"
            size="sm"
            icon={<Download size={14} />}
            loading={downloadingKind === "diff"}
            disabled={!data}
            onClick={() => void runDownload("diff", "agent.diff")}
          >
            导出补丁
          </Button>
          {variant === "page" ? (
            <Button variant="secondary" size="sm" onClick={onClose}>
              {closeLabel ?? "返回任务"}
            </Button>
          ) : (
            <button
              type="button"
              onClick={onClose}
              aria-label={closeLabel ?? "关闭结果审查"}
              title={closeLabel ?? "关闭结果审查"}
              className="rounded-lg p-1.5 text-ink3 transition-colors hover:bg-muted hover:text-ink"
            >
              <X size={18} />
            </button>
          )}
        </div>
      </header>

      {exportError ? (
        <div className="shrink-0 px-4 pt-3 sm:px-6">
          <Alert tone="danger">{exportError}</Alert>
        </div>
      ) : null}

      {loading && !data ? (
        <div className="flex min-h-0 flex-1 items-center justify-center gap-2 text-sm text-ink3">
          <Spinner /> 加载审查数据…
        </div>
      ) : error && !data ? (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
          <Alert tone="danger" className="max-w-md">
            {error}
          </Alert>
          <Button variant="secondary" size="sm" onClick={reload}>
            重试
          </Button>
        </div>
      ) : data ? (
        <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
          <ReviewFileList
            files={files}
            stats={stats}
            selectedPath={selected?.path ?? ""}
            onSelect={setSelectedPath}
            totalAdditions={summary?.total_additions ?? 0}
            totalDeletions={summary?.total_deletions ?? 0}
            validationReturnCode={validation?.returncode ?? "—"}
            artifactCount={summary?.artifacts.length ?? 0}
          />

          <main className="min-w-0 flex-1 overflow-y-auto">
            <div className="space-y-4 p-4 sm:p-5">
              {data.warnings.map((warning) => (
                <Alert key={warning} tone="warning">
                  {warning}
                </Alert>
              ))}

              {selected ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="truncate font-mono text-[13px] font-medium text-ink" title={selected.path}>
                        {selected.path}
                      </span>
                      <span className="shrink-0 font-mono text-[12px] tabular-nums">
                        <span className="text-success">+{selectedStats?.additions ?? 0}</span>{" "}
                        <span className="text-danger">-{selectedStats?.deletions ?? 0}</span>
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Segmented
                        ariaLabel="差异视图模式"
                        value={mode}
                        onChange={setMode}
                        options={[
                          { value: "split", label: "并排", icon: <Columns2 size={13} /> },
                          { value: "inline", label: "内联" },
                        ]}
                      />
                      <Button
                        variant={collapse ? "secondary" : "ghost"}
                        size="sm"
                        icon={collapse ? <EyeOff size={13} /> : <Eye size={13} />}
                        onClick={() => setCollapse((prev) => !prev)}
                      >
                        {collapse ? "展开全部区域" : "折叠未更改区域"}
                      </Button>
                    </div>
                  </div>
                  <Suspense
                    fallback={
                      <div role="status" className="flex items-center gap-2 p-4 text-sm text-ink3">
                        <Spinner /> 正在加载代码差异
                      </div>
                    }
                  >
                    <DiffViewer
                      key={`${runId}:${selected.path}`}
                      file={selected}
                      mode={mode}
                      collapseUnchanged={collapse}
                      wrap={isNarrow}
                    />
                  </Suspense>
                </>
              ) : (
                <p className="py-16 text-center text-sm text-ink3">没有可审查的代码差异。</p>
              )}

              <ValidationPanel validation={validation} />
              <ArtifactList
                artifacts={summary?.artifacts ?? []}
                onDownload={handleArtifact}
                downloadingKind={downloadingKind}
              />
            </div>
          </main>
        </div>
      ) : null}
    </div>
  );
}
