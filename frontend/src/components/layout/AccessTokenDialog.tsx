import { useEffect, useState } from "react";
import { Eye, EyeOff, KeyRound } from "lucide-react";

import { setToken, useAccessToken } from "../../lib/token";
import { Badge, Button, Field, Modal, inputCls } from "../ui";

export function AccessTokenDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { configured } = useAccessToken();
  const [token, setTokenValue] = useState("");
  const [showToken, setShowToken] = useState(false);

  useEffect(() => {
    if (open) {
      setTokenValue("");
      setShowToken(false);
    }
  }, [open]);

  const handleSave = () => {
    const trimmed = token.trim();
    if (!trimmed) {
      return;
    }
    setToken(trimmed);
    setTokenValue("");
    onClose();
  };

  const handleClear = () => {
    setToken(null);
    setTokenValue("");
  };

  return (
    <Modal open={open} onClose={onClose} title="访问令牌" className="max-w-md">
      <div className="space-y-4">
        <div className="flex items-center justify-between rounded-xl bg-muted/70 px-3 py-2.5">
          <span className="flex items-center gap-2 text-[13px] text-ink2">
            <KeyRound size={15} />
            当前状态
          </span>
          <Badge tone={configured ? "success" : "neutral"}>{configured ? "已配置" : "未配置"}</Badge>
        </div>
        <Field
          label="访问令牌"
          htmlFor="access-token-input"
          hint="本机部署默认不需要令牌；仅当后端设置了 MIGRATION_AGENT_API_TOKEN 时填写同一值；令牌只保存在当前标签页会话中，关闭标签页失效。"
        >
          <div className="relative">
            <input
              id="access-token-input"
              type={showToken ? "text" : "password"}
              value={token}
              onChange={(event) => setTokenValue(event.target.value)}
              placeholder={configured ? "已保存，输入新令牌可覆盖" : "粘贴访问令牌…"}
              className={`${inputCls} pr-10`}
              autoComplete="off"
            />
            <button
              type="button"
              onClick={() => setShowToken((prev) => !prev)}
              aria-label={showToken ? "隐藏访问令牌" : "显示访问令牌"}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-ink3 hover:bg-muted hover:text-ink"
            >
              {showToken ? <EyeOff size={15} /> : <Eye size={15} />}
            </button>
          </div>
        </Field>
        <div className="flex items-center justify-between pt-1">
          <Button variant="ghost" size="sm" onClick={handleClear} disabled={!configured && !token.trim()}>
            清除
          </Button>
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" onClick={onClose}>
              取消
            </Button>
            <Button variant="primary" size="sm" onClick={handleSave} disabled={!token.trim()}>
              保存
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
