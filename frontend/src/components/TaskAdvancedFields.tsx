import { Form, Input, InputNumber } from "antd";

import "./TaskAdvancedFields.css";

export function TaskAdvancedFields() {
  return (
    <div className="advanced-fields">
      <div className="advanced-fields__grid">
        <Form.Item label="镜像名称" name="image">
          <Input className="mono-input" autoComplete="off" spellCheck={false} />
        </Form.Item>
        <Form.Item label="超时秒数" name="timeout_seconds">
          <InputNumber min={1} max={7200} />
        </Form.Item>
        <Form.Item label="模型名称（可选）" name="model_name">
          <Input
            className="mono-input"
            autoComplete="off"
            spellCheck={false}
            placeholder="留空使用 worker 默认模型…"
          />
        </Form.Item>
        <Form.Item label="固定提交（可选）" name="source_commit">
          <Input
            className="mono-input"
            autoComplete="off"
            spellCheck={false}
            placeholder="Git commit SHA…"
          />
        </Form.Item>
      </div>

      <div className="advanced-fields__group">
        <h3 className="advanced-fields__title">调用预算 / BUDGET</h3>
        <div className="advanced-fields__grid advanced-fields__grid--three">
          <Form.Item label="模型调用上限" name={["budget", "max_model_calls"]}>
            <InputNumber min={0} max={1000} />
          </Form.Item>
          <Form.Item label="工具调用上限" name={["budget", "max_tool_calls"]}>
            <InputNumber min={0} max={5000} />
          </Form.Item>
          <Form.Item label="修复轮数上限" name={["budget", "max_repair_rounds"]}>
            <InputNumber min={0} max={50} />
          </Form.Item>
          <Form.Item label="Token 上限" name={["budget", "max_tokens"]}>
            <InputNumber min={0} max={20_000_000} />
          </Form.Item>
          <Form.Item label="时间上限（秒）" name={["budget", "max_seconds"]}>
            <InputNumber min={1} max={7200} />
          </Form.Item>
          <Form.Item label="执行轮数上限" name={["budget", "max_execute_turns"]}>
            <InputNumber min={1} max={1000} />
          </Form.Item>
          <Form.Item label="计划尝试上限" name={["budget", "max_plan_attempts"]}>
            <InputNumber min={1} max={100} />
          </Form.Item>
          <Form.Item label="工具失败上限" name={["budget", "max_tool_failures"]}>
            <InputNumber min={1} max={100} />
          </Form.Item>
          <Form.Item label="上下文字符上限" name={["budget", "max_context_chars"]}>
            <InputNumber min={1000} max={5_000_000} />
          </Form.Item>
        </div>
      </div>

      <div className="advanced-fields__group">
        <h3 className="advanced-fields__title">上下文与范围 / SCOPE</h3>
        <div className="advanced-fields__grid">
          <Form.Item label="上下文文件上限" name="max_context_files">
            <InputNumber min={1} max={500} />
          </Form.Item>
          <Form.Item label="上下文字节上限" name="max_context_bytes">
            <InputNumber min={1} max={5_000_000} />
          </Form.Item>
        </div>
        <div className="advanced-fields__grid advanced-fields__grid--stacked">
          <Form.Item label="包含范围（每行一项）" name="scope_include">
            <Input.TextArea rows={3} className="mono-input" spellCheck={false} />
          </Form.Item>
          <Form.Item label="排除范围（每行一项）" name="scope_exclude">
            <Input.TextArea rows={3} className="mono-input" spellCheck={false} />
          </Form.Item>
          <Form.Item label="核心文件（每行一项）" name="core_files">
            <Input.TextArea rows={3} className="mono-input" spellCheck={false} />
          </Form.Item>
        </div>
      </div>
    </div>
  );
}
