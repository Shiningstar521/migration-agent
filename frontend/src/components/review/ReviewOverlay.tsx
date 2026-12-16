import * as Dialog from "@radix-ui/react-dialog";

import { ReviewContent } from "./ReviewContent";

/** Full-screen review overlay built on Radix Dialog (Esc + focus restore). */
export function ReviewOverlay({
  open,
  runId,
  onClose,
}: {
  open: boolean;
  runId: string | null | undefined;
  onClose: () => void;
}) {
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          onClose();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[var(--overlay-mask)]" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-1/2 z-50 flex h-[92vh] w-[96vw] max-w-[1400px] -translate-x-1/2 -translate-y-1/2 animate-fade-up flex-col overflow-hidden rounded-2xl border border-line bg-bg shadow-[var(--shadow-popover)] focus:outline-none"
        >
          <Dialog.Title className="sr-only">结果审查</Dialog.Title>
          {open && runId ? (
            <ReviewContent runId={runId} onClose={onClose} variant="overlay" />
          ) : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
