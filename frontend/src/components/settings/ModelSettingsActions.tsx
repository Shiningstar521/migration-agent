import { PlugZap, Save, Trash2 } from "lucide-react";

import { Button } from "../ui";

export function ModelSettingsActions({
  configured,
  busy,
  testing,
  saving,
  confirmClear,
  onRequestClear,
  onCancelClear,
  onClear,
  onTest,
  onSave,
}: {
  configured: boolean;
  busy: boolean;
  testing: boolean;
  saving: boolean;
  confirmClear: boolean;
  onRequestClear: () => void;
  onCancelClear: () => void;
  onClear: () => void;
  onTest: () => void;
  onSave: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5">
      {confirmClear ? (
        <div className="flex flex-wrap items-center gap-2 text-[13px] text-ink2">
          <span>确认清除模型设置？</span>
          <Button variant="danger" size="sm" loading={saving} onClick={onClear}>
            确认清除
          </Button>
          <Button variant="ghost" size="sm" disabled={saving} onClick={onCancelClear}>
            取消
          </Button>
        </div>
      ) : (
        <Button
          variant="ghost"
          size="sm"
          icon={<Trash2 size={14} />}
          disabled={!configured || busy}
          onClick={onRequestClear}
        >
          清除设置
        </Button>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          icon={<PlugZap size={15} />}
          loading={testing}
          disabled={busy}
          onClick={onTest}
        >
          测试连接
        </Button>
        <Button
          variant="primary"
          icon={<Save size={15} />}
          loading={saving}
          disabled={busy}
          onClick={onSave}
        >
          保存设置
        </Button>
      </div>
    </div>
  );
}
