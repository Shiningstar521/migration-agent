import { useCallback, useEffect, useRef, useState } from "react";

import { ApiClientError } from "../api/client";
import { fetchArtifactText, getReviewSummary } from "../api/endpoints";
import type {
  FileSnapshotArtifact,
  ReviewData,
  ValidationArtifact,
} from "../api/types";
import { errorMessage } from "../lib/api";
import { decodeSnapshotContents, reconstructDiffFiles } from "../lib/reviewBuild";

function isMissing(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    (error.status === 404 || error.code === "not_found")
  );
}

type Result<T> = { ok: true; value: T } | { ok: false; error: unknown };

function settle<T>(promise: Promise<T>): Promise<Result<T>> {
  return promise.then(
    (value): Result<T> => ({ ok: true, value }),
    (error): Result<T> => ({ ok: false, error }),
  );
}

export function useReviewData(runId: string | null | undefined) {
  const [data, setData] = useState<ReviewData | null>(null);
  const [loading, setLoading] = useState(Boolean(runId));
  const [error, setError] = useState<string | null>(null);
  const requestSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async (targetRunId: string) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = requestSeqRef.current + 1;
    requestSeqRef.current = seq;
    setData(null);
    setLoading(true);
    setError(null);
    try {
      const [summaryResult, diffResult, snapshotResult, resultArtifact] = await Promise.all([
        settle(getReviewSummary(targetRunId, controller.signal)),
        settle(fetchArtifactText(targetRunId, "diff", controller.signal)),
        settle(fetchArtifactText(targetRunId, "initial_snapshot", controller.signal)),
        settle(fetchArtifactText(targetRunId, "result", controller.signal)),
      ]);
      if (seq !== requestSeqRef.current || controller.signal.aborted) {
        return;
      }
      if (!summaryResult.ok) {
        throw summaryResult.error;
      }
      const summary = summaryResult.value;
      const warnings: string[] = [];

      let diffText = "";
      if (diffResult.ok) {
        diffText = diffResult.value;
      } else if (isMissing(diffResult.error)) {
        warnings.push("缺少补丁产物（agent.diff），无法展示代码差异。");
      } else {
        throw diffResult.error;
      }

      let originalFiles: Record<string, string> = {};
      if (snapshotResult.ok) {
        try {
          const snapshot = JSON.parse(snapshotResult.value) as Partial<FileSnapshotArtifact>;
          if (snapshot.contents && typeof snapshot.contents === "object") {
            originalFiles = decodeSnapshotContents(snapshot.contents);
          }
        } catch {
          originalFiles = {};
          warnings.push("初始快照产物无法解析，部分文件将回退为原始补丁文本。");
        }
      } else if (isMissing(snapshotResult.error)) {
        warnings.push("缺少初始快照产物（initial-snapshot.json），部分文件将回退为原始补丁文本。");
      } else {
        throw snapshotResult.error;
      }

      let resultValidation: ValidationArtifact | null = null;
      if (resultArtifact.ok) {
        try {
          const parsed = JSON.parse(resultArtifact.value) as { validation?: unknown };
          if (parsed.validation && typeof parsed.validation === "object") {
            resultValidation = parsed.validation as ValidationArtifact;
          }
        } catch {
          warnings.push("结果产物无法解析，验收输出可能不完整。");
        }
      } else if (isMissing(resultArtifact.error)) {
        warnings.push("缺少结果产物（agent-result.json），验收输出可能不完整。");
      } else {
        throw resultArtifact.error;
      }

      const files = diffText ? reconstructDiffFiles(diffText, originalFiles) : [];
      if (seq !== requestSeqRef.current) {
        return;
      }
      setData({
        summary,
        files,
        validation: summary.validation ?? resultValidation,
        warnings,
      });
    } catch (caught) {
      if (seq === requestSeqRef.current && !controller.signal.aborted) {
        setError(errorMessage(caught, "加载审查数据失败"));
        setData(null);
      }
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!runId) {
      abortRef.current?.abort();
      setData(null);
      setError(null);
      setLoading(false);
      return;
    }
    void load(runId);
    return () => {
      requestSeqRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, [load, runId]);

  const reload = useCallback(() => {
    if (runId) {
      void load(runId);
    }
  }, [load, runId]);

  const initialLoading = Boolean(runId) && data === null && error === null;
  return { data, loading: loading || initialLoading, error, reload };
}
