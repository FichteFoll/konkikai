/** Explains the AniList colors of the playlist's episode numbers and show titles. */
export function AnilistColorLegend() {
  return (
    <div className="space-y-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
      <p className="font-medium text-foreground">Playlist color hints</p>
      <p>
        <span className="font-medium text-foreground">Episode numbers</span>
      </p>
      <ul className="list-inside list-disc space-y-0.5">
        <li>
          <span className="font-semibold text-red-600 dark:text-red-400">Red</span> — above
          the current item, with a real skip/order problem: some episode between your
          AniList progress and this number is not sitting between the current row and
          this one.
        </li>
        <li>
          <span className="font-semibold text-yellow-500 dark:text-yellow-300">Yellow</span>{" "}
          — at/below current, more than one ahead of your list, and intermediate
          episodes are not between the current row and this one (playing it would not
          advance AniList, or order is wrong).
        </li>
        <li>
          <span className="font-semibold text-emerald-600 dark:text-emerald-400">Green</span>{" "}
          — next episode for AniList (progress is one below), or the current row when
          progress is already at/above this episode.
        </li>
        <li>
          <span className="font-semibold text-blue-600 dark:text-blue-400">Blue</span> — not
          the current row, and your list progress is already at/above this episode.
        </li>
      </ul>
      <p className="pt-1">
        <span className="font-medium text-foreground">Show titles</span>
      </p>
      <ul className="list-inside list-disc space-y-0.5">
        <li>
          <span className="font-semibold text-red-600 dark:text-red-400">Red</span> — matched
          on AniList but not on your list.
        </li>
        <li>
          <span className="font-semibold text-yellow-500 dark:text-yellow-300">Yellow</span> —{" "}
          dropped.
        </li>
        <li>
          <span className="font-semibold text-emerald-600 dark:text-emerald-400">Green</span>{" "}
          — completed.
        </li>
        <li>
          <span className="font-semibold text-blue-600 dark:text-blue-400">Blue</span> — paused
          or planning.
        </li>
        <li>Watching / repeating — normal text.</li>
      </ul>
    </div>
  );
}
