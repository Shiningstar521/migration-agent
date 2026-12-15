import { useEffect, useRef, useState } from "react";

import { ApiClientError } from "../api/client";
import { downloadArtifact, getRun, getTask } from "../api/endpoints";
import type {
  ArtifactModel,
  ResultArtifact,
  RunDetail,
  RunListItem,
  TaskModel,
} from "../api/types";
import {
  decodeSnapshotContents,
  reconstructDiffFiles,
  type DiffFileView,
} from "../utils/diff";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

function pickRun(runs: RunListItem[], runQuery: string | null): RunListItem | null {
  if (runQuery) {
    const selected = runs.find((item) => item.id === runQuery);
    if (selected) {
      return selected;
    }
  }
  return runs.length > 0 ? runs[runs.length - 1] : null;
}

async function artifactText(runId: string, kind: string): Promise<string | null> {
  try {
    const blob = await downloadArtifact(runId, kind);
    return await blob.text();
  } catch (error) {
    if (error instanceof ApiClientError && error.status === 404) {
      return null;
    }
    throw error;
  }
}

export function useReviewData(taskId: string, runQuery: string | null) {
  const [task, setTask] = useState<TaskModel | null>(null);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [artifacts, setArtifacts] = useState<ArtifactModel[]>([]);
  const [files, setFiles] = useState<DiffFileView[]>([]);
  const [validation, setValidation] = useState<ResultArtifact["validation"] | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const requestSeq = useRef(0);

  useEffect(() => {
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    let active = true;
    const load = async () => {
      setLoading(true);
      setPageError(null);
      setWarnings([]);
      try {
        const response = await getTask(taskId);
        if (!active || seq !== requestSeq.current) {
          return;
        }
        setTask(response.task);
        const selected = pickRun(response.runs, runQuery);
        if (!selected) {
          setRun(null);
          setArtifacts([]);
          setFiles([]);
          setValidation(null);
          return;
        }
        const status = await getRun(selected.id);
        if (!active || seq !== requestSeq.current) {
          return;
        }
        setRun(status.run);
        setArtifacts(status.artifacts);
        const kinds = new Set(status.artifacts.map((item) => item.kind));
        const loadKind = async (kind: string) => {
          if (!kinds.has(kind)) {
            return { text: null, missing: true };
          }
          const text = await artifactText(selected.id, kind);
          return { text, missing: text === null };
        };
        const [diffResult, resultResult, snapshotResult] = await Promise.all([
          loadKind("diff"),
          loadKind("result"),
          loadKind("initial_snapshot"),
        ]);
        if (!active || seq !== requestSeq.current) {
          return;
        }
        const nextWarnings: string[] = [];
        if (snapshotResult.missing) {
          nextWarnings.push("未找到初始快照产物，差异左侧可能不完整。");
        }
        if (diffResult.missing) {
          nextWarnings.push("未找到差异产物。");
        }
        if (resultResult.missing) {
          nextWarnings.push("未找到结果摘要产物。");
        }

        let originals: Record<string, string> = {};
        if (snapshotResult.text) {
          try {
            const parsed: unknown = JSON.parse(snapshotResult.text);
            if (!isRecord(parsed) || !isRecord(parsed.contents)) {
              throw new Error("invalid snapshot");
            }
            originals = decodeSnapshotContents(parsed.contents as Record<string, string>);
          } catch {
            nextWarnings.push("初始快照解析失败，差异左侧按空文件处理。");
          }
        }

        let parsedResult: ResultArtifact | null = null;
        if (resultResult.text) {
          try {
            const parsed: unknown = JSON.parse(resultResult.text);
            if (!isRecord(parsed)) {
              throw new Error("invalid result");
            }
            parsedResult = parsed as ResultArtifact;
          } catch {
            nextWarnings.push("结果摘要解析失败。");
          }
        }

        let nextFiles: DiffFileView[] = [];
        if (diffResult.text) {
          try {
            nextFiles = reconstructDiffFiles(diffResult.text, originals);
          } catch {
            nextWarnings.push("差异产物解析失败。");
          }
        }
        const changed = Array.isArray(parsedResult?.changed_files)
          ? parsedResult.changed_files.filter(
              (item): item is string => typeof item === "string" && item.trim().length > 0,
            )
          : [];
        if (nextFiles.length > 0) {
          const existing = new Set(nextFiles.map((item) => item.path));
          for (const path of changed) {
            if (!existing.has(path)) {
              nextFiles.push({
                path,
                patch: "",
                original: originals[path] ?? "",
                modified: null,
                error: "差异产物中缺少该文件",
              });
            }
          }
        }
        setFiles(nextFiles);
        setValidation(parsedResult?.validation ?? null);
        setWarnings(nextWarnings);
      } catch (error) {
        if (active && seq === requestSeq.current) {
          setPageError(messageOf(error, "加载审查结果失败"));
        }
      } finally {
        if (active && seq === requestSeq.current) {
          setLoading(false);
        }
      }
    };
    void Promise.resolve().then(load);
    return () => {
      active = false;
    };
  }, [runQuery, taskId]);

  return { task, run, artifacts, files, validation, warnings, loading, pageError };
}
