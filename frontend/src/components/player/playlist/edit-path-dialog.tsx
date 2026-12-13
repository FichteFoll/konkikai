import { createPortal } from "react-dom";
import { useEffect, useState } from "react";
import type { MediaItem } from "@/lib/player/types";
import { useEscapeKey } from "@/lib/use-escape-key";

export function EditPathDialog({
  item,
  onSave,
  onClose,
}: {
  item: MediaItem;
  onSave: (next: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(item.source);
  useEffect(() => {
    setValue(item.source);
  }, [item]);
  useEscapeKey(onClose);

  // z-[70]: above fixed transport (z-50) and settings sheet (z-60)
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
        role="dialog"
        aria-modal="true"
        aria-labelledby="edit-path-title"
        // Mobile: sit above the transport bar (--transport-bar-h) + home indicator
        className="relative z-10 w-full max-w-lg rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl max-sm:mb-[var(--transport-bar-h)] sm:mb-0 sm:rounded-2xl sm:pb-4"
      >
        <h2 id="edit-path-title" className="text-lg font-semibold tracking-tight">
          Edit playlist entry
        </h2>
        <p className="mt-1 text-xs text-muted-foreground">
          Original Syncplay line (filename or URL). Display title is derived from this.
        </p>
        <textarea
          value={value}
          onChange={(e) => setValue(e.target.value)}
          rows={3}
          className="mt-3 max-h-[40dvh] w-full resize-y break-all rounded-xl border border-border bg-secondary/40 px-3 py-2 font-mono text-sm outline-none focus:ring-2 focus:ring-playing/40"
          autoFocus
        />
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary"
            onClick={onClose}
          >
            Cancel
          </button>
          <button
            type="button"
            className="rounded-lg bg-foreground px-3 py-2 text-sm font-medium text-background"
            onClick={() => {
              onSave(value);
              onClose();
            }}
          >
            Save
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
