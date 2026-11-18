import { AnilistMediaCard, type AnilistMediaCardModel } from "@/components/player/anilist/media-card";
import { Button } from "@/components/ui/button";

export type ShowPick = AnilistMediaCardModel & {
  files: Array<{ path: string; name?: string; episode?: number; source?: string }>;
};

/** Selectable AniList show previews with select-all / clear for the Progress and Search add flows. */
export function ShowPicker({
  shows,
  selectedIds,
  onChange,
  disabled,
}: {
  shows: ShowPick[];
  selectedIds: Set<number>;
  onChange: (next: Set<number>) => void;
  disabled?: boolean;
}) {
  const allSelected = shows.length > 0 && shows.every((s) => selectedIds.has(s.id));

  return (
    <div className="mt-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">
          {selectedIds.size} of {shows.length} show{shows.length === 1 ? "" : "s"} selected
        </p>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={disabled || shows.length === 0}
          onClick={() => {
            if (allSelected) onChange(new Set());
            else onChange(new Set(shows.map((s) => s.id)));
          }}
        >
          {allSelected ? "Clear selection" : "Select all"}
        </Button>
      </div>
      <div className="grid max-h-[45dvh] grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-2">
        {shows.map((show) => {
          const selected = selectedIds.has(show.id);
          const fileNote =
            show.files.length === 1
              ? `Ep ${show.files[0]?.episode ?? "?"} · ${show.files[0]?.source ?? "local"}`
              : `${show.files.length} files`;
          return (
            <AnilistMediaCard
              key={show.id}
              card={show}
              selected={selected}
              disabled={disabled}
              onClick={() => {
                const next = new Set(selectedIds);
                if (next.has(show.id)) next.delete(show.id);
                else next.add(show.id);
                onChange(next);
              }}
              accessory={
                <p className="mt-1 text-xs text-muted-foreground">
                  <span className="font-mono">#{show.id}</span>
                  {" · "}
                  {fileNote}
                </p>
              }
            />
          );
        })}
      </div>
    </div>
  );
}
