import { useState } from "react";
import { Group, ListPlus, Plus, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { MarkerDialog } from "@/components/player/marker-dialog";
import { Button } from "@/components/ui/button";
import { isQueueAboveSeparatorActionMany } from "@/lib/player/playlist-markers";
import { usePlayerStore } from "@/lib/player/store";

/**
 * Sticky playlist title with the Add button, or the actions for the
 * selected rows while multi-selecting.
 */
export function PlaylistHeader({
  selecting,
  selectedIds,
  onAdd,
  onDeleteSelection,
  onClearSelection,
}: {
  selecting: boolean;
  selectedIds: string[];
  onAdd: () => void;
  onDeleteSelection: () => void;
  onClearSelection: () => void;
}) {
  const playlist = usePlayerStore((s) => s.playlist);
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const insertSection = usePlayerStore((s) => s.insertSection);
  const [groupOpen, setGroupOpen] = useState(false);

  const count = selectedIds.length;
  const queue = isQueueAboveSeparatorActionMany(
    selectedIds.map((id) => playlist.findIndex((it) => it.id === id)).filter((i) => i >= 0),
    playlist.map((it) => it.source),
  );

  const playSelectionNext = () => {
    playNextMany(selectedIds);
    toast(
      count === 1
        ? queue
          ? "Queued"
          : "Play next"
        : queue
          ? `Queued ${count}`
          : `${count} play next`,
    );
    onClearSelection();
  };

  return (
    <>
      {/*
        Top padding lives ON the sticky header (not the scroll section).
        Section pt-* left a gap above sticky top-0 so rows scrolled through
        and stayed visible above the title/Add chrome.
      */}
      <div className="sticky top-0 z-20 -mx-4 mb-3 flex items-end justify-between gap-2 border-b border-border/40 bg-background px-4 pt-4 pb-2.5 md:-mx-6 md:px-6 md:pt-4">
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-medium tracking-tight text-muted-foreground">
            Syncplay Playlist
            <span className="ml-2 font-mono text-sm font-normal tabular-nums opacity-80">
              {playlist.length}
            </span>
          </h2>
        </div>
        {selecting ? (
          <div
            className="flex shrink-0 flex-wrap items-center justify-end gap-1.5"
            data-playlist-selection-actions
          >
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={count === 0}
              onClick={playSelectionNext}
            >
              <ListPlus className="size-4" />
              {queue ? "Queue" : "Next"}
              {count > 0 ? (
                <span className="font-mono text-xs tabular-nums opacity-70">{count}</span>
              ) : null}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={count === 0}
              onClick={() => setGroupOpen(true)}
            >
              <Group className="size-4" />
              Group
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              className="text-destructive hover:text-destructive"
              disabled={count === 0}
              onClick={onDeleteSelection}
              title="Delete selected (Del)"
            >
              <Trash2 className="size-4" />
              Delete
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={onClearSelection}
              aria-label="Clear selection"
            >
              <X className="size-4" />
              Clear
            </Button>
          </div>
        ) : (
          <Button type="button" variant="secondary" size="sm" className="shrink-0" onClick={onAdd}>
            <Plus className="size-4" />
            Add
          </Button>
        )}
      </div>
      {groupOpen ? (
        <MarkerDialog
          title="Group selection"
          description="Moves the selected rows together into a new section with this name."
          allowSeparator={false}
          onClose={() => setGroupOpen(false)}
          onSave={(name) => {
            if (!insertSection(name, selectedIds)) {
              toast.error("Only separators and markers are selected");
              return;
            }
            onClearSelection();
          }}
        />
      ) : null}
    </>
  );
}
