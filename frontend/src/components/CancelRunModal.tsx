import { Button, Modal } from "antd";

interface CancelRunModalProps {
  open: boolean;
  busy: boolean;
  cancelling: boolean;
  onClose: () => void;
  onConfirm: () => void;
}

export function CancelRunModal({
  open,
  busy,
  cancelling,
  onClose,
  onConfirm,
}: CancelRunModalProps) {
  return (
    <Modal
      open={open}
      title="取消迁移任务？"
      onCancel={() => {
        if (!busy) {
          onClose();
        }
      }}
      footer={
        <div className="detail-modal__footer">
          <Button autoInsertSpace={false} disabled={busy} onClick={onClose}>
            返回
          </Button>
          <Button
            type="primary"
            danger
            autoInsertSpace={false}
            disabled={busy}
            onClick={onConfirm}
          >
            {cancelling ? "正在取消…" : "确认取消"}
          </Button>
        </div>
      }
    >
      <p className="detail-modal__text">
        取消是任务级操作：worker 会在节点、模型或工具边界协作停止。任务副本中已经产生的修改会保留，源仓库保持只读。
      </p>
    </Modal>
  );
}
