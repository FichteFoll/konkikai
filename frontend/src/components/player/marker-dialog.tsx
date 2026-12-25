import { createPortal } from "react-dom";
import { useState } from "react";
import { useEscapeKey } from "@/lib/use-escape-key";

/**
 * Asks for a section name, for "Add marker below", for grouping the
 * selected rows and for renaming a section, and for naming a sub-playlist.
 * Layering and placement match EditPathDialog.
 */
export function MarkerDialog({
  title,
  description,
  allowSeparator,
  initialName = "",
  saveLabel,
  placeholder = "Section name",
  maxLength,
  onSave,
  onClose,
}: {
  title: string;
  description: string;
  /** An empty name adds a plain separator instead of being rejected. */
  allowSeparator: boolean;
  initialName?: string;
  /** Submit button text instead of "Add section" / "Add separator". */
  saveLabel?: string;
  placeholder?: string;
  maxLength?: number;
  onSave: (name: string) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(initialName);
  const blank = !name.trim();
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
      <form
        role="dialog"
        aria-modal="true"
        aria-labelledby="marker-dialog-title"
        className="relative z-10 w-full max-w-lg rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl sm:rounded-2xl sm:pb-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (blank && !allowSeparator) return;
          onSave(name);
          onClose();
        }}
      >
        <h2 id="marker-dialog-title" className="text-lg font-semibold tracking-tight">
          {title}
        </h2>
        <p className="mt-1 text-xs text-muted-foreground">{description}</p>
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={placeholder}
          maxLength={maxLength}
          className="mt-3 w-full rounded-xl border border-border bg-secondary/40 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-playing/40"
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
            type="submit"
            disabled={blank && !allowSeparator}
            className="rounded-lg bg-foreground px-3 py-2 text-sm font-medium text-background disabled:opacity-50"
          >
            {saveLabel ?? (blank ? "Add separator" : "Add section")}
          </button>
        </div>
      </form>
    </div>,
    document.body,
  );
}
