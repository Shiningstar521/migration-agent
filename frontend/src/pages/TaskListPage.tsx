import { useCallback, useEffect, useRef, useState } from "react";
import type { TableProps } from "antd";
import { Alert, Button, Table } from "antd";
import { Link } from "react-router";

import { listTasks } from "../api/endpoints";
import type { TaskListItem } from "../api/types";
import { StatusTag } from "../components/StatusTag";
import { TaskListMobile } from "../components/TaskListMobile";
import { formatTimestamp, shortId } from "../utils/format";
import "./TaskListPage.css";

const PAGE_LIMIT = 20;

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "加载任务列表失败";
}

export function TaskListPage() {
  const [items, setItems] = useState<TaskListItem[]>([]);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestSeq = useRef(0);

  const load = useCallback(async (nextOffset: number) => {
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    setLoading(true);
    setError(null);
    try {
      const data = await listTasks(PAGE_LIMIT, nextOffset);
      if (seq !== requestSeq.current) {
        return;
      }
      setItems(data.items);
      setOffset(data.offset ?? nextOffset);
    } catch (err) {
      if (seq !== requestSeq.current) {
        return;
      }
      setError(errorMessage(err));
      setItems([]);
    } finally {
      if (seq === requestSeq.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    let active = true;
    listTasks(PAGE_LIMIT, 0)
      .then((data) => {
        if (!active || seq !== requestSeq.current) {
          return;
        }
        setItems(data.items);
        setOffset(data.offset ?? 0);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!active || seq !== requestSeq.current) {
          return;
        }
        setError(errorMessage(err));
        setItems([]);
      })
      .finally(() => {
        if (active && seq === requestSeq.current) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const columns: NonNullable<TableProps<TaskListItem>["columns"]> = [
    {
      title: "来源 / SOURCE",
      key: "source",
      width: 280,
      render: (_, record) => (
        <span className="cell-path" title={record.source_path}>
          {record.source_path}
        </span>
      ),
    },
    {
      title: "验收 / ACCEPTANCE",
      key: "acceptance",
      width: 250,
      render: (_, record) => (
        <span className="cell-path" title={record.acceptance_path}>
          {record.acceptance_path}
        </span>
      ),
    },
    {
      title: "状态 / STATUS",
      key: "status",
      width: 120,
      render: (_, record) => <StatusTag status={record.status} />,
    },
    {
      title: "最近运行 / RUN",
      key: "run",
      width: 200,
      render: (_, record) =>
        record.latest_run ? (
          <span className="run-cell">
            <span className="mono muted">{shortId(record.latest_run.id)}</span>
            <StatusTag status={record.latest_run.status} />
          </span>
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      title: "更新时间 / UPDATED",
      key: "updated",
      width: 170,
      render: (_, record) => (
        <span className="mono cell-time">
          {formatTimestamp(record.updated_at ?? record.created_at)}
        </span>
      ),
    },
    {
      title: "操作 / ACTIONS",
      key: "actions",
      width: 150,
      render: (_, record) => (
        <span className="row-actions">
          <Link className="text-link" to={`/tasks/${record.id}`}>
            查看
          </Link>
          {record.latest_run ? (
            <Link className="text-link" to={`/tasks/${record.id}/review`}>
              审查
            </Link>
          ) : null}
        </span>
      ),
    },
  ];

  const firstIndex = items.length > 0 ? offset + 1 : 0;
  const lastIndex = offset + items.length;

  return (
    <section className="page task-list-page page-enter" aria-labelledby="tasks-title">
      <header className="page-header">
        <div>
          <p className="page-kicker">
            <span className="page-kicker__index">01</span>
            Task ledger
          </p>
          <h1 id="tasks-title" className="page-title">
            迁移任务
          </h1>
          <p className="page-lead">
            查看每次 Pydantic V1 → V2 迁移的计划、确认点、执行事件与审查结果。
            任务事实以数据库为准，页面只读取并提交明确动作。
          </p>
        </div>
        <dl className="page-meta" aria-label="列表摘要">
          <div className="page-meta__row">
            <dt className="page-meta__label">Records</dt>
            <dd className="page-meta__value">
              {firstIndex}–{lastIndex}
            </dd>
          </div>
          <div className="page-meta__row">
            <dt className="page-meta__label">Page limit</dt>
            <dd className="page-meta__value">{PAGE_LIMIT}</dd>
          </div>
          <div className="page-meta__row">
            <dt className="page-meta__label">Mode</dt>
            <dd className="page-meta__value">LOCAL / HOST</dd>
          </div>
        </dl>
      </header>

      <div className="task-list-toolbar">
        <span className="task-list-toolbar__note mono" aria-live="polite">
          {loading ? "正在读取任务记录…" : error ? "读取失败" : `本页 ${items.length} 条记录`}
        </span>
        <div className="task-list-toolbar__actions">
          <Button
            autoInsertSpace={false}
            onClick={() => void load(offset)}
            disabled={loading}
          >
            {loading ? "刷新中…" : "刷新"}
          </Button>
          <Link className="button-link button-link--primary" to="/tasks/new">
            新建任务
          </Link>
        </div>
      </div>

      {error ? (
        <div className="task-list-error">
          <Alert
            type="error"
            showIcon={false}
            title="无法读取任务列表"
            description={error}
          />
        </div>
      ) : loading ? (
        <div className="task-list-loading" role="status" aria-live="polite">
          <span className="visually-hidden">正在读取任务记录…</span>
          {[0, 1, 2].map((row) => (
            <div className="task-list-loading__row" key={row}>
              <span className="skeleton-line skeleton-line--wide" />
              <span className="skeleton-line" />
              <span className="skeleton-line skeleton-line--short" />
            </div>
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="empty-state">
          <span className="empty-state__index" aria-hidden="true">
            00
          </span>
          <div className="empty-state__body">
            <h2 className="empty-state__title">尚无迁移任务</h2>
            <p className="empty-state__text">
              提交第一个 Pydantic 迁移任务后，计划、确认状态与执行事件会记录在这里。
            </p>
            <Link className="button-link" to="/tasks/new">
              新建迁移任务
            </Link>
          </div>
        </div>
      ) : (
        <div className="task-table-frame" aria-busy={loading}>
          <Table<TaskListItem>
            className="task-table"
            rowKey="id"
            columns={columns}
            dataSource={items}
            pagination={false}
            tableLayout="fixed"
            scroll={{ x: 1170 }}
          />
        </div>
      )}

      {!error && !loading && items.length > 0 ? <TaskListMobile items={items} /> : null}

      <nav className="pagination-bar" aria-label="任务列表分页">
        <Button
          autoInsertSpace={false}
          onClick={() => void load(Math.max(0, offset - PAGE_LIMIT))}
          disabled={loading || offset === 0}
        >
          上一页
        </Button>
        <span className="mono muted">
          偏移 {offset} / 每页 {PAGE_LIMIT}
        </span>
        <Button
          autoInsertSpace={false}
          onClick={() => void load(offset + PAGE_LIMIT)}
          disabled={loading || items.length < PAGE_LIMIT}
        >
          下一页
        </Button>
      </nav>
    </section>
  );
}
