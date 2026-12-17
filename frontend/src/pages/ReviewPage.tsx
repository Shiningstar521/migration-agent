import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { getTask } from "../api/endpoints";
import type { Run } from "../api/types";
import { ReviewContent } from "../components/review/ReviewContent";
import { Alert, Spinner } from "../components/ui";
import { errorMessage } from "../lib/api";
import { selectReviewRun } from "../lib/reviewRun";

/** Full-page review fallback: /app/tasks/:taskId/review?run=<runId>. */
export function ReviewPage() {
  const { taskId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const runParam = searchParams.get("run");
  const [runs, setRuns] = useState<Run[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [taskMissing, setTaskMissing] = useState(false);
  const seqRef = useRef(0);

  useEffect(() => {
    const seq = seqRef.current + 1;
    seqRef.current = seq;
    if (!taskId) {
      setTaskMissing(true);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    getTask(taskId)
      .then((data) => {
        if (seq !== seqRef.current) {
          return;
        }
        setRuns(data.runs);
        setTaskMissing(false);
      })
      .catch((caught) => {
        if (seq !== seqRef.current) {
          return;
        }
        if ((caught as { status?: number })?.status === 404) {
          setTaskMissing(true);
        } else {
          setError(errorMessage(caught, "加载任务失败"));
        }
      })
      .finally(() => {
        if (seq === seqRef.current) {
          setLoading(false);
        }
      });
    return () => {
      seqRef.current += 1;
    };
  }, [taskId]);

  const target = selectReviewRun(runs, runParam);

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center gap-2 text-sm text-ink3">
        <Spinner /> 加载审查数据…
      </div>
    );
  }

  if (taskMissing) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <p className="text-2xl font-semibold tracking-tight text-ink">任务不存在</p>
        <Link to="/app" className="mt-2 text-sm font-medium text-accent hover:underline">
          返回工作区
        </Link>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <Alert tone="danger" className="max-w-md">
          {error}
        </Alert>
        <button
          type="button"
          onClick={() => navigate(`/app/tasks/${taskId}`)}
          className="text-sm font-medium text-accent hover:underline"
        >
          返回任务
        </button>
      </div>
    );
  }

  if (!target.run) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <p className="text-2xl font-semibold tracking-tight text-ink">暂无可审查的代码差异</p>
        <p className="text-sm text-ink2">任务完成并生成 diff 产物后，才能查看结果审查。</p>
        <button
          type="button"
          onClick={() => navigate(`/app/tasks/${taskId}`)}
          className="mt-2 rounded-xl bg-accent px-4 py-2 text-sm font-medium text-bg transition-colors hover:bg-accent-hover"
        >
          返回任务
        </button>
      </div>
    );
  }

  const returnTo = `/app/tasks/${taskId}?run=${encodeURIComponent(target.run.id)}`;
  return (
    <div className="flex h-full min-w-0 flex-col overflow-hidden bg-bg">
      {target.missing ? (
        <div className="shrink-0 px-4 pt-3">
          <Alert tone="info">指定的运行记录不存在，已显示最新可用运行。</Alert>
        </div>
      ) : null}
      <div className="min-h-0 flex-1">
        <ReviewContent
          runId={target.run.id}
          variant="page"
          closeLabel="返回任务"
          onClose={() => navigate(returnTo)}
        />
      </div>
    </div>
  );
}
