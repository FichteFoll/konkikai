import { Button } from "@/components/ui/button";

/** Adds the selected files, optionally queued as next. */
export function SelectionBar({
  count,
  queueLabel,
  onAdd,
}: {
  count: number;
  /** "Queue" when a marker follows the playing row, else "Next". */
  queueLabel: string;
  onAdd: (queue: boolean) => void;
}) {
  return (
    <div className="shrink-0 border-t border-border bg-background/95 px-3 py-2.5 backdrop-blur">
      <div className="flex gap-2">
        <Button type="button" className="min-w-0 flex-1" onClick={() => onAdd(false)}>
          Add {count}
        </Button>
        <Button
          type="button"
          variant="secondary"
          className="min-w-0 flex-1"
          onClick={() => onAdd(true)}
        >
          {`Add & ${queueLabel}`}
        </Button>
      </div>
    </div>
  );
}
