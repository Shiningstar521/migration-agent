import { Link } from "react-router";

import type { TaskListItem } from "../api/types";
import { StatusTag } from "./StatusTag";
import { formatTimestamp, shortId } from "../utils/format";
import "./TaskListMobile.css";

export function TaskListMobile({ items }: { items: TaskListItem[] }) {
  return (
    <ol className="task-records" aria-label="迁移任务记录">
      {items.map((item) => (
        <li className="task-record" key={item.id}>
          <div className="task-record__head">
            <span className="task-record__index mono">{shortId(item.id)}</span>
            <StatusTag status={item.status} />
          </div>
          <p className="task-record__path mono">{item.source_path}</p>
          <dl className="task-record__meta">
            <div>
              <dt>验收契约</dt>
              <dd className="mono">{item.acceptance_path}</dd>
            </div>
            <div>
              <dt>最近运行</dt>
              <dd>
                {item.latest_run ? (
                  <span className="task-record__run">
                    <span className="mono muted">{shortId(item.latest_run.id)}</span>
                    <StatusTag status={item.latest_run.status} />
                  </span>
                ) : (
                  "—"
                )}
              </dd>
            </div>
            <div>
              <dt>更新时间</dt>
              <dd className="mono">
                {formatTimestamp(item.updated_at ?? item.created_at)}
              </dd>
            </div>
          </dl>
          <div className="task-record__actions">
            <Link className="text-link" to={`/tasks/${item.id}`}>
              查看
            </Link>
            {item.latest_run ? (
              <Link className="text-link" to={`/tasks/${item.id}/review`}>
                审查
              </Link>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  );
}
