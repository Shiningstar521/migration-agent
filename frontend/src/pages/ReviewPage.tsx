import { useState } from "react";
import { Alert, Button } from "antd";
import { Link, useParams, useSearchParams } from "react-router";

import { downloadArtifact } from "../api/endpoints";
import { ArtifactList } from "../components/ArtifactList";
import { DiffViewer, type DiffMode } from "../components/DiffViewer";
import { StatusTag } from "../components/StatusTag";
import { ValidationPanel } from "../components/ValidationPanel";
import { useReviewData } from "../hooks/useReviewData";
import { triggerBlobDownload } from "../utils/download";
import { formatTimestamp, shortId } from "../utils/format";
import "./ReviewPage.css";

function sourceState(value: boolean | null): string {
  if (value === true) return "源仓库未改变";
  if (value === false) return "源仓库有变化";
  return "源仓库状态未知";
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

export function ReviewPage() {
  const { taskId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const runQuery = searchParams.get("run");
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [mode, setMode] = useState<DiffMode>(() =>
    window.matchMedia("(max-width: 920px)").matches ? "inline" : "sideBySide",
  );
  const [busyKind, setBusyKind] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const { task, run, artifacts, files, validation, warnings, loading, pageError } =
    useReviewData(taskId, runQuery);

  const selectedFile =
    files.find((item) => item.path === selectedPath) ?? files[0] ?? null;
  const hasDiff = artifacts.some((item) => item.kind === "diff");

  const download = async (kind: string) => {
    if (!run || busyKind !== null) {
      return;
    }
    setBusyKind(kind);
    setDownloadError(null);
    try {
      const blob = await downloadArtifact(run.id, kind);
      triggerBlobDownload(blob, kind === "diff" ? "agent.diff" : `${kind}.artifact`);
    } catch (error) {
      setDownloadError(messageOf(error, "下载产物失败"));
    } finally {
      setBusyKind(null);
    }
  };

  if (loading) {
    return (
      <section className="page review-page page-enter" aria-labelledby="review-title">
        <ReviewHeader task={task} run={run} />
        <div className="review-loading" role="status" aria-live="polite">
          <span className="skeleton-line" />
          <p className="mono muted">正在读取审查产物…</p>
        </div>
      </section>
    );
  }

  if (pageError) {
    return (
      <section className="page review-page page-enter" aria-labelledby="review-title">
        <ReviewHeader task={task} run={run} />
        <div className="review-error">
          <Alert
            type="error"
            showIcon={false}
            title="无法加载审查结果"
            description={pageError}
          />
          <Link className="text-link" to="/tasks">
            返回任务列表
          </Link>
        </div>
      </section>
    );
  }

  if (!task || !run) {
    return (
      <section className="page review-page page-enter" aria-labelledby="review-title">
        <ReviewHeader task={task} run={run} />
        <div className="review-empty">
          <span className="review-empty__index" aria-hidden="true">
            00
          </span>
          <div>
            <h2 className="review-empty__title">尚无审查对象</h2>
            <p className="review-empty__text">该任务还没有可审查的运行记录。</p>
            <Link className="button-link" to="/tasks">
              返回任务列表
            </Link>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="page review-page page-enter" aria-labelledby="review-title">
      <ReviewHeader task={task} run={run} />

      <div className="review-topbar">
        <div className="review-topbar__state">
          <StatusTag status={run.status} />
          <span className="review-topbar__meta mono">
            {sourceState(run.source_unchanged)}
          </span>
          <span className="review-topbar__meta mono">
            完成于 {formatTimestamp(run.finished_at)}
          </span>
        </div>
        <div className="review-topbar__actions">
          <Button
            type="primary"
            autoInsertSpace={false}
            disabled={!hasDiff || busyKind !== null}
            onClick={() => void download("diff")}
          >
            {busyKind === "diff" ? "正在导出…" : "导出补丁"}
          </Button>
          <Link className="text-link" to={`/tasks/${task.id}?run=${run.id}`}>
            返回任务详情
          </Link>
        </div>
      </div>

      {downloadError ? (
        <Alert
          className="review-alert"
          type="error"
          showIcon={false}
          title="下载失败"
          description={downloadError}
        />
      ) : null}

      {warnings.length > 0 ? (
        <div className="review-warnings">
          {warnings.map((warning) => (
            <Alert
              key={warning}
              className="review-alert"
              type="warning"
              showIcon={false}
              title={warning}
            />
          ))}
        </div>
      ) : null}

      <div className="review-grid">
        <nav className="review-files" aria-label="变更文件">
          <p className="review-files__kicker mono">Changed files / {files.length}</p>
          {files.length === 0 ? (
            <p className="review-files__empty">—</p>
          ) : (
            <ul className="review-files__list">
              {files.map((file) => {
                const active = selectedFile?.path === file.path;
                return (
                  <li key={file.path}>
                    <button
                      type="button"
                      className={
                        active
                          ? "review-files__item review-files__item--active"
                          : "review-files__item"
                      }
                      aria-pressed={active}
                      onClick={() => setSelectedPath(file.path)}
                    >
                      {file.path}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </nav>

        <div className="review-main" data-testid="diff-viewer">
          {selectedFile ? (
            <DiffViewer file={selectedFile} mode={mode} onModeChange={setMode} />
          ) : (
            <div className="review-empty review-empty--diff">
              <span className="review-empty__index" aria-hidden="true">
                00
              </span>
              <div>
                <h2 className="review-empty__title">尚无可用代码差异</h2>
                <p className="review-empty__text">
                  差异产物尚未生成，或当前运行没有产生代码变更。
                </p>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="review-lower">
        <ValidationPanel validation={validation} />
        <ArtifactList
          artifacts={artifacts}
          onDownload={(kind) => void download(kind)}
          busyKind={busyKind}
        />
      </div>
    </section>
  );
}

function ReviewHeader({
  task,
  run,
}: {
  task: { id: string; source_path: string } | null;
  run: { id: string; status: string } | null;
}) {
  return (
    <header className="page-header">
      <div>
        <p className="page-kicker">
          <span className="page-kicker__index">04</span>
          Diff review
        </p>
        <h1 id="review-title" className="page-title">
          结果审查
        </h1>
        <p className="page-lead">
          {task
            ? `任务 ${shortId(task.id)} · 来源仓库 ${task.source_path}`
            : "核对模型修改、验收结论与产物，确认无误后导出补丁。"}
        </p>
      </div>
      <dl className="page-meta" aria-label="审查摘要">
        <div className="page-meta__row">
          <dt className="page-meta__label">Run</dt>
          <dd className="page-meta__value">{run ? shortId(run.id) : "—"}</dd>
        </div>
        <div className="page-meta__row">
          <dt className="page-meta__label">Task</dt>
          <dd className="page-meta__value">{task ? shortId(task.id) : "—"}</dd>
        </div>
        <div className="page-meta__row">
          <dt className="page-meta__label">Code theme</dt>
          <dd className="page-meta__value">MIGRATION PAPER</dd>
        </div>
      </dl>
    </header>
  );
}
