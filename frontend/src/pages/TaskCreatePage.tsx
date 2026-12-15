import { useEffect, useRef, useState } from "react";
import { Alert, Button, Collapse, Form, Input, Select } from "antd";
import { Link, useNavigate, useSearchParams } from "react-router";

import { createTask, getTask } from "../api/endpoints";
import { TaskAdvancedFields } from "../components/TaskAdvancedFields";
import {
  DEFAULT_TASK_FORM,
  formValuesFromTask,
  toTaskCreateRequest,
  type TaskFormValues,
} from "../utils/taskForm";
import "./TaskCreatePage.css";

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

export function TaskCreatePage() {
  const [form] = Form.useForm<TaskFormValues>();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const fromTaskId = searchParams.get("from");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [prefillError, setPrefillError] = useState<string | null>(null);
  const busyRef = useRef(false);

  useEffect(() => {
    if (!fromTaskId) {
      return;
    }
    let active = true;
    getTask(fromTaskId)
      .then((response) => {
        if (!active) {
          return;
        }
        form.setFieldsValue(formValuesFromTask(response));
        setPrefillError(null);
      })
      .catch((error: unknown) => {
        if (!active) {
          return;
        }
        setPrefillError(messageOf(error, "无法加载原任务配置"));
      });
    return () => {
      active = false;
    };
  }, [form, fromTaskId]);

  const submit = async (values: TaskFormValues) => {
    if (busyRef.current) {
      return;
    }
    busyRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const body = await createTask(toTaskCreateRequest(values));
      navigate(`/tasks/${body.task_id}`);
    } catch (error) {
      setSubmitError(messageOf(error, "提交任务失败"));
    } finally {
      busyRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <section className="page create-page page-enter" aria-labelledby="create-title">
      <header className="page-header">
        <div>
          <p className="page-kicker">
            <span className="page-kicker__index">02</span>
            New migration run
          </p>
          <h1 id="create-title" className="page-title">
            新建迁移任务
          </h1>
          <p className="page-lead">
            固定一次 Pydantic V1 → V2 迁移的仓库来源、独立验收契约与调用预算。
            提交后任务进入队列，由 worker 接管执行。
          </p>
        </div>
        <dl className="page-meta" aria-label="表单说明">
          <div className="page-meta__row">
            <dt className="page-meta__label">Execution</dt>
            <dd className="page-meta__value">WORKER</dd>
          </div>
          <div className="page-meta__row">
            <dt className="page-meta__label">Defaults</dt>
            <dd className="page-meta__value">12 CALLS</dd>
          </div>
          <div className="page-meta__row">
            <dt className="page-meta__label">Source</dt>
            <dd className="page-meta__value">READ ONLY</dd>
          </div>
        </dl>
      </header>

      <div className="create-layout">
        <Form<TaskFormValues>
          form={form}
          layout="vertical"
          className="create-form"
          initialValues={DEFAULT_TASK_FORM}
          onFinish={(values) => void submit(values)}
          aria-label="新建迁移任务表单"
        >
          {prefillError ? (
            <Alert
              className="create-alert"
              type="warning"
              showIcon={false}
              title="无法预填原任务配置"
              description={`${prefillError}；可以继续手动填写并提交。`}
            />
          ) : null}

          <section className="form-section" aria-labelledby="create-basics">
            <div className="form-section__heading">
              <span className="form-section__index mono">A</span>
              <h2 id="create-basics" className="form-section__title">
                基本信息
              </h2>
            </div>
            <Form.Item
              label="来源仓库路径"
              name="source"
              rules={[
                { required: true, whitespace: true, message: "请填写来源仓库路径" },
              ]}
            >
              <Input
                className="mono-input"
                autoComplete="off"
                spellCheck={false}
                placeholder="/path/to/repository…"
              />
            </Form.Item>
            <Form.Item
              label="验收契约路径"
              name="acceptance"
              rules={[
                { required: true, whitespace: true, message: "请填写验收契约路径" },
              ]}
            >
              <Input
                className="mono-input"
                autoComplete="off"
                spellCheck={false}
                placeholder="/path/to/test_contract.py…"
              />
            </Form.Item>
            <div className="create-form__grid">
              <Form.Item label="工作区根目录" name="workspace_root">
                <Input
                  className="mono-input"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="work/agent-tasks…"
                />
              </Form.Item>
              <Form.Item label="验证模式" name="validation_mode">
                <Select
                  options={[
                    { value: "host", label: "host · 本机子进程" },
                    { value: "docker", label: "docker · 容器隔离" },
                  ]}
                />
              </Form.Item>
            </div>
            <Form.Item label="目标环境路径（可选）" name="target_project">
              <Input
                className="mono-input"
                autoComplete="off"
                spellCheck={false}
                placeholder="/path/to/target-environment…"
              />
            </Form.Item>
          </section>

          <Collapse
            className="create-advanced"
            items={[
              {
                key: "advanced",
                label: (
                  <span className="create-advanced__label">
                    高级配置 <span className="mono">· 预算、范围与镜像</span>
                  </span>
                ),
                children: <TaskAdvancedFields />,
              },
            ]}
          />

          {submitError ? (
            <Alert
              className="create-alert"
              type="error"
              showIcon={false}
              title="提交失败"
              description={submitError}
            />
          ) : null}

          <div className="create-actions">
            <Button
              htmlType="submit"
              type="primary"
              autoInsertSpace={false}
              disabled={submitting}
            >
              {submitting ? "正在入队…" : "提交迁移任务"}
            </Button>
            <Link className="text-link" to="/tasks">
              返回任务列表
            </Link>
          </div>
        </Form>

        <aside className="create-aside" aria-label="提交前检查">
          <h2 className="create-aside__title">提交前检查</h2>
          <ol className="create-aside__list">
            <li>
              <span className="create-aside__index mono">01</span>
              <div>
                <strong>源仓库只读</strong>
                <p>所有修改只会发生在任务副本中，源目录保持不变。</p>
              </div>
            </li>
            <li>
              <span className="create-aside__index mono">02</span>
              <div>
                <strong>独立验收契约</strong>
                <p>验收测试必须位于任务副本之外，页面不修改契约内容。</p>
              </div>
            </li>
            <li>
              <span className="create-aside__index mono">03</span>
              <div>
                <strong>人工确认计划</strong>
                <p>模型提交计划后任务暂停，由你在详情页批准或拒绝。</p>
              </div>
            </li>
          </ol>
          <p className="create-aside__note mono">
            API 不接受模型密钥或 base_url 覆盖。
          </p>
        </aside>
      </div>
    </section>
  );
}
