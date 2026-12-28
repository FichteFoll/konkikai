import { Button } from "@/components/ui/button";

/** Adds the selected files, optionally queued as next. */
export function SelectionBar({
  count,
  queueLabel,
  target = null,
  canQueue = true,
  onAdd,
}: {
  count: number;
  /** "Queue" for a sub-playlist or when a marker follows the playing row, else "Next". */
  queueLabel: string;
  /** Name of the sub-playlist the files go to, shown as "Add to <name>". */
  target?: string | null;
  /** Offer "Add & Next/Queue", which for a sub-playlist also copies into the room's playlist. */
  canQueue?: boolean;
  onAdd: (queue: boolean) => void;
}) {
  return (
    <div className="shrink-0 border-t border-border bg-background/95 px-3 py-2.5 backdrop-blur">
      <div className="flex gap-2">
        <Button type="button" className="min-w-0 flex-1" onClick={() => onAdd(false)}>
          {target != null ? (
            <>
              <span className="truncate">{`Add to ${target}`}</span>
              <span className="font-mono text-xs tabular-nums opacity-70">{count}</span>
            </>
          ) : (
            <>Add {count}</>
          )}
        </Button>
        {!canQueue ? null : (
          <Button
            type="button"
            variant="secondary"
            className="min-w-0 flex-1"
            onClick={() => onAdd(true)}
          >
            {`Add & ${queueLabel}`}
          </Button>
        )}
      </div>
    </div>
  );
}
