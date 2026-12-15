import { useState } from "react";
import { Button, Input, Modal } from "antd";

import { getToken, setToken } from "../api/client";
import "./TokenSettings.css";

export function TokenSettings() {
  const [open, setOpen] = useState(false);
  const [configured, setConfigured] = useState(false);
  const [value, setValue] = useState("");

  const openDialog = () => {
    setConfigured(getToken() !== null);
    setValue("");
    setOpen(true);
  };

  const closeDialog = () => {
    setOpen(false);
    setValue("");
  };

  const save = () => {
    setToken(value);
    setConfigured(getToken() !== null);
    closeDialog();
  };

  const clear = () => {
    setToken(null);
    setConfigured(false);
    setValue("");
  };

  return (
    <>
      <button
        type="button"
        className="token-trigger"
        aria-haspopup="dialog"
        onClick={openDialog}
      >
        <span>访问令牌</span>
        <span className="token-trigger__state">
          {getToken() ? "已配置" : "未配置"}
        </span>
      </button>
      <Modal
        open={open}
        title="API 访问令牌"
        onCancel={closeDialog}
        footer={null}
        width={520}
      >
        <div className="token-modal">
          <p className="token-modal__note">
            令牌只保存在当前标签页的 sessionStorage 中，用于携带
            <span className="mono"> Authorization: Bearer </span>
            请求头。后端未配置 <span className="mono">MIGRATION_AGENT_API_TOKEN</span>{" "}
            时保持留空即可。
          </p>
          <label className="field-label" htmlFor="api-token-input">
            Bearer Token
          </label>
          <Input.Password
            id="api-token-input"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            autoComplete="off"
            spellCheck={false}
            placeholder="粘贴访问令牌…"
            aria-describedby="api-token-state"
          />
          <p id="api-token-state" className="field-hint">
            当前状态：{configured ? "已配置令牌" : "未配置令牌"}
          </p>
          <div className="token-modal__actions">
            <Button type="primary" onClick={save}>
              保存令牌
            </Button>
            <Button onClick={clear} disabled={!configured}>
              清除令牌
            </Button>
            <Button type="text" onClick={closeDialog}>
              取消
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
