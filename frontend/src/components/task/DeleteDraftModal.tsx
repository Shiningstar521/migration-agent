import { Trash2 } from "lucide-react";

import { Button, Modal } from "../ui";

export function DeleteDraftModal({
  open,
  deleting,
  error,
  onClose,
  onConfirm,
}: {
  open: boolean;
  deleting: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: () => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title="删除草稿任务？">
      <p className="text-[13px] leading-6 text-ink2">
        删除后任务配置与对话记录不可恢复。仅草稿任务可以删除，已开始或已完成的任务不受影响。
      </p>
      {error ? <p className="mt-2 text-[12.5px] text-danger">{error}</p> : null}
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="secondary" disabled={deleting} onClick={onClose}>
          取消
        </Button>
        <Button variant="danger" icon={<Trash2 size={14} />} loading={deleting} onClick={onConfirm}>
          删除
        </Button>
      </div>
    </Modal>
  );
}
