import { SettingsSection } from "@/components/player/settings/setting-controls";

export function UsageHelp() {
  return (
    <SettingsSection title="How to use">
      <ul className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3 text-sm text-muted-foreground">
        <li>
          <span className="font-medium text-foreground">Drag</span> — hold the grip on the left of a
          row, then move to reorder. A dashed line marks where a single row or a block of
          consecutive rows came from, to drop it back there.
        </li>
        <li>
          <span className="font-medium text-foreground">Esc</span> or{" "}
          <span className="font-medium text-foreground">
            drop onto &quot;Drop here to cancel&quot;
          </span>{" "}
          — ends a drag without moving anything.
        </li>
        <li>
          <span className="font-medium text-foreground">Long-press the grip</span> — multi-select;
          tap rows to toggle, drag a selected grip to move the block. Header actions become
          Queue/Next, Delete, and Clear (sticky while you scroll).
        </li>
        <li>
          <span className="font-medium text-foreground">Swipe left</span> on a row — play next if it
          is already above a separator line; otherwise queue it just above the separator.
        </li>
        <li>
          <span className="font-medium text-foreground">Swipe right</span> — select or deselect that
          row.
        </li>
        <li>
          <span className="font-medium text-foreground">Double-tap a title</span> — play that item
          now.
        </li>
        <li>
          <span className="font-medium text-foreground">Long-press a title</span> — copy the parsed
          name; in multi-select, selects the range from the last selected row through this one
          (inclusive).
        </li>
        <li>
          <span className="font-medium text-foreground">Drop onto a group&apos;s name</span> —
          appends the dragged rows to that group; also works for collapsed groups.
        </li>
        <li>
          <span className="font-medium text-foreground">Ctrl+F</span> (Cmd+F on macOS) — filter the
          playlist by title or file name; in the log, the browser&apos;s own search.
        </li>
        <li>
          <span className="font-medium text-foreground">⋯ menu</span> — edit the original Syncplay
          line or remove the row.
        </li>
        <li>
          <span className="font-medium text-foreground">Transport</span> — next/prev skip chapters
          when present; long-press next/prev jumps to the next/previous playlist item. Skip buttons
          use your skip amount.
        </li>
      </ul>
    </SettingsSection>
  );
}
