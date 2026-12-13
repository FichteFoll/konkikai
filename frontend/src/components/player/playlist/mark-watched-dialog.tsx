import { createPortal } from "react-dom";
import {
  MARK_WATCHED_CHOICE_LABEL,
  markWatchedQuestion,
  type MarkWatchedChoice,
} from "@/lib/player/anilist-mark";
import { useEscapeKey } from "@/lib/use-escape-key";

const CHOICE_HINT: Record<MarkWatchedChoice, string> = {
  keep_dates: "progress only, dates unchanged",
  restart: "new start date, end date cleared",
  rewatch: "set to rewatching, dates kept",
};

/**
 * Asks how marking episode 1 treats an AniList entry that already has progress.
 * Layering matches ConfirmDialog.
 */
export function MarkWatchedDialog({
  showTitle,
  progress,
  choices,
  onChoose,
  onClose,
}: {
  showTitle: string;
  progress: number;
  choices: MarkWatchedChoice[];
  onChoose: (choice: MarkWatchedChoice) => void;
  onClose: () => void;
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
        aria-labelledby="mark-watched-dialog-title"
        aria-describedby="mark-watched-dialog-message"
        className="relative z-10 w-full max-w-lg rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl max-sm:mb-[var(--transport-bar-h)] sm:mb-0 sm:rounded-2xl sm:pb-4"
      >
        <h2 id="mark-watched-dialog-title" className="text-lg font-semibold tracking-tight">
          Mark episode 1 watched?
        </h2>
        <p id="mark-watched-dialog-message" className="mt-1 text-sm text-muted-foreground">
          <span className="font-medium text-foreground">{showTitle}</span>
          <br />
          {markWatchedQuestion(progress)}
        </p>
        <div className="mt-4 flex flex-col gap-2">
          {choices.map((choice) => (
            <button
              key={choice}
              type="button"
              className="rounded-lg bg-secondary px-3 py-2 text-left text-sm hover:bg-secondary/80"
              onClick={() => {
                onChoose(choice);
                onClose();
              }}
            >
              <span className="font-medium">{MARK_WATCHED_CHOICE_LABEL[choice]}</span>
              <span className="block text-xs text-muted-foreground">{CHOICE_HINT[choice]}</span>
            </button>
          ))}
        </div>
        <div className="mt-2 flex justify-end">
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary"
            onClick={onClose}
            autoFocus
          >
            Cancel
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
