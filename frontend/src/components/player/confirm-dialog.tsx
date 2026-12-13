import { createPortal } from "react-dom";
import { useEscapeKey } from "@/lib/use-escape-key";

/** Yes/no question, by default before a destructive action. Layering matches EditPathDialog. */
export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  onConfirm,
  alternativeLabel,
  onAlternative,
  onClose,
  destructive = true,
}: {
  title: string;
  message: string;
  confirmLabel: string;
  onConfirm: () => void;
  /** Optional milder action offered next to the destructive one. */
  alternativeLabel?: string;
  onAlternative?: () => void;
  onClose: () => void;
  /** Styles the confirm button as destructive; `false` uses the primary style. */
  destructive?: boolean;
}) {
  useEscapeKey(onClose);

  return createPortal(
    <div
      data-overlay
      className="fixed inset-0 z-[70] flex items-end justify-center sm:items-center"
    >
      <button
        type="button"
        className="absolute inset-0 bg-black/50"
        aria-label="Close"
        onClick={onClose}
      />
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-dialog-title"
        aria-describedby="confirm-dialog-message"
        className="relative z-10 w-full max-w-lg rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl max-sm:mb-[var(--transport-bar-h)] sm:mb-0 sm:rounded-2xl sm:pb-4"
      >
        <h2 id="confirm-dialog-title" className="text-lg font-semibold tracking-tight">
          {title}
        </h2>
        <p id="confirm-dialog-message" className="mt-1 text-sm text-muted-foreground">
          {message}
        </p>
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary"
            onClick={onClose}
            autoFocus
          >
            Cancel
          </button>
          {alternativeLabel && onAlternative ? (
            <button
              type="button"
              className="rounded-lg bg-secondary px-3 py-2 text-sm font-medium hover:bg-secondary/80"
              onClick={() => {
                onAlternative();
                onClose();
              }}
            >
              {alternativeLabel}
            </button>
          ) : null}
          <button
            type="button"
            className={`rounded-lg ${destructive ? "bg-destructive" : "bg-primary"} px-3 py-2 text-sm font-medium text-primary-foreground hover:opacity-90`}
            onClick={() => {
              onConfirm();
              onClose();
            }}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
