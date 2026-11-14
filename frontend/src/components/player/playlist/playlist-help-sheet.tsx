import { useState } from "react";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import {
  ANILIST_EPISODE_TONE_MEANING,
  ANILIST_TITLE_DEFAULT_MEANING,
  ANILIST_TITLE_TONE_MEANING,
  ANILIST_TONE_CLASS,
} from "@/lib/player/anilist-tones";
import { usePlayerStore } from "@/lib/player/store";
import {
  swipeActionHelp,
  type SwipeActionId,
  type SwipeDirection,
} from "@/lib/player/swipe-actions";
import { cn } from "@/lib/utils";

type HelpEntry = { gesture: string; effect: string };
type InputMode = "touch" | "mouse";

const MENU_HELP: HelpEntry = {
  gesture: "⋮ menu",
  effect:
    "Looks the row up on AniList or IMDb, fixes its AniList match, marks its episode as watched on AniList, adds the next episode, or the one after your AniList progress when that differs, picks a file of the same episode to download or add below, adds a marker below it, edits its path or removes it.",
};

const TRANSPORT_EFFECT =
  "On the transport bar: jumps to the previous or next playlist item. A tap or click skips chapters when the file has them.";

const TOUCH_HELP_BEFORE_SWIPES: HelpEntry[] = [
  {
    gesture: "Drag the grip",
    effect:
      "Moves the row. A dashed line marks where it came from, to drop it back there. Dragging a group's header moves the group with its rows.",
  },
  {
    gesture: 'Drop on "Drop here to cancel"',
    effect: "Ends a drag without moving anything.",
  },
  {
    gesture: "Long-press the grip",
    effect:
      "Starts multi-select. Tap rows to add or remove them, drag a selected grip to move all of them. The header then offers Queue or Next, Group and Delete.",
  },
];

const TOUCH_HELP_AFTER_SWIPES: HelpEntry[] = [
  {
    gesture: "Double-tap a row",
    effect: "Plays it now. A file missing locally also opens its download picker.",
  },
  {
    gesture: "Long-press a row",
    effect:
      "Copies its title and episode. In multi-select, selects every row from the last selected one through this one.",
  },
  {
    gesture: "Drop on a group's name",
    effect: "Appends the dragged rows to that group, also when it is collapsed.",
  },
  {
    gesture: "Tap outside the playlist",
    effect: "Leaves multi-select, like the X in the header.",
  },
  MENU_HELP,
];

const MOUSE_HELP: HelpEntry[] = [
  {
    gesture: "Double-click a row",
    effect: "Plays it now. A file missing locally also opens its download picker.",
  },
  {
    gesture: "Shift+click",
    effect:
      "Starts multi-select, then selects every row from the last selected one through the clicked one. While selecting, a plain click adds or removes a row.",
  },
  {
    gesture: "Drag the grip",
    effect:
      "Moves the row, or the selection when dragging a selected grip. Drop on a group's name to append to that group.",
  },
  {
    gesture: 'Esc, or drop on "Drop here to cancel"',
    effect: "Cancels a drag without moving anything.",
  },
  {
    gesture: "Long-press a row",
    effect:
      "Copies its title and episode. In multi-select, selects every row from the last selected one through this one.",
  },
  {
    gesture: "Click outside the playlist",
    effect: "Leaves multi-select, like the X in the header.",
  },
  MENU_HELP,
  { gesture: "Space", effect: "Plays or pauses." },
  { gesture: "← / →", effect: "Seeks back or forward by the seek step." },
  { gesture: "↑ / ↓", effect: "Raises or lowers the volume." },
  {
    gesture: "N / P",
    effect: "Next or previous chapter, or playlist item when there is no further chapter.",
  },
  { gesture: "M", effect: "Mutes or unmutes." },
  { gesture: "Del", effect: "Removes the selected rows, asking first when there are several." },
  {
    gesture: "Ctrl+F / Cmd+F",
    effect:
      "Filters the playlist by title or file name. In the room log, the browser's own search.",
  },
  { gesture: "?", effect: "Opens this help." },
];

function touchHelp(swipes: Record<SwipeDirection, SwipeActionId>): HelpEntry[] {
  const swipeEntries: HelpEntry[] = [];
  if (swipes.left !== "none") {
    swipeEntries.push({ gesture: "Swipe left", effect: swipeActionHelp(swipes.left) });
  }
  if (swipes.right !== "none") {
    swipeEntries.push({ gesture: "Swipe right", effect: swipeActionHelp(swipes.right) });
  }
  return [...TOUCH_HELP_BEFORE_SWIPES, ...swipeEntries, ...TOUCH_HELP_AFTER_SWIPES];
}

/** The transport bar exists only on LAN clients, so its entry is left out on the host. */
function helpEntries(
  mode: InputMode,
  isLocal: boolean,
  swipes: Record<SwipeDirection, SwipeActionId>,
): HelpEntry[] {
  const entries = mode === "touch" ? touchHelp(swipes) : MOUSE_HELP;
  if (isLocal) return entries;
  const gesture = mode === "touch" ? "Long-press previous / next" : "Hold previous / next";
  return [...entries, { gesture, effect: TRANSPORT_EFFECT }];
}

function prefersTouch() {
  return window.matchMedia("(pointer: coarse)").matches;
}

/** Gestures, shortcuts and the AniList color legend of the playlist. */
export function PlaylistHelpSheet() {
  const open = usePlayerStore((s) => s.playlistHelpOpen);
  const closePlaylistHelp = usePlayerStore((s) => s.closePlaylistHelp);

  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next) closePlaylistHelp();
      }}
    >
      <SheetContent className="mx-auto max-h-[85dvh] max-w-2xl overflow-y-auto pb-8 min-[42rem]:border-x">
        <PlaylistHelpContent />
      </SheetContent>
    </Sheet>
  );
}

function PlaylistHelpContent() {
  // Mounted per opening, so the list follows the current pointer each time.
  const [mode, setMode] = useState<InputMode>(() => (prefersTouch() ? "touch" : "mouse"));
  const other: InputMode = mode === "touch" ? "mouse" : "touch";
  const isLocal = usePlayerStore((s) => s.isLocal);
  const swipeLeft = usePlayerStore((s) => s.swipeLeft);
  const swipeRight = usePlayerStore((s) => s.swipeRight);

  return (
    <div className="space-y-6">
      <SheetHeader>
        <SheetTitle>Playlist help</SheetTitle>
      </SheetHeader>
      <section className="space-y-2">
        <div className="flex items-baseline justify-between gap-2">
          <h3 className="text-sm font-medium">
            {mode === "touch" ? "Touch" : "Mouse and keyboard"}
          </h3>
          <button
            type="button"
            className="text-xs font-medium text-playing hover:underline"
            onClick={() => setMode(other)}
          >
            {other === "touch" ? "Show touch" : "Show mouse and keyboard"}
          </button>
        </div>
        <HelpList entries={helpEntries(mode, isLocal, { left: swipeLeft, right: swipeRight })} />
      </section>
      <AnilistLegend />
    </div>
  );
}

function HelpList({ entries }: { entries: HelpEntry[] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[minmax(0,12rem)_1fr] sm:gap-y-2">
      {entries.map(({ gesture, effect }) => (
        <div key={gesture} className="contents">
          <dt className="pt-1 font-medium sm:pt-0">{gesture}</dt>
          <dd className="text-muted-foreground">{effect}</dd>
        </div>
      ))}
    </dl>
  );
}

const EPISODE_TONES = Object.keys(ANILIST_EPISODE_TONE_MEANING) as Array<
  keyof typeof ANILIST_EPISODE_TONE_MEANING
>;
const TITLE_TONES = Object.keys(ANILIST_TITLE_TONE_MEANING) as Array<
  keyof typeof ANILIST_TITLE_TONE_MEANING
>;

function AnilistLegend() {
  return (
    <section className="space-y-3">
      <h3 className="text-sm font-medium">AniList colors</h3>
      <div className="space-y-1">
        <h4 className="text-xs font-medium text-muted-foreground">Episode numbers</h4>
        <ul className="space-y-1 text-sm">
          {EPISODE_TONES.map((tone) => (
            <LegendEntry
              key={tone}
              swatch="E05"
              swatchClass={cn("font-mono text-xs", ANILIST_TONE_CLASS[tone])}
              meaning={ANILIST_EPISODE_TONE_MEANING[tone]}
            />
          ))}
        </ul>
      </div>
      <div className="space-y-1">
        <h4 className="text-xs font-medium text-muted-foreground">Show titles</h4>
        <ul className="space-y-1 text-sm">
          {TITLE_TONES.map((tone) => (
            <LegendEntry
              key={tone}
              swatch="Title"
              swatchClass={ANILIST_TONE_CLASS[tone]}
              meaning={ANILIST_TITLE_TONE_MEANING[tone]}
            />
          ))}
          <LegendEntry
            swatch="Title"
            swatchClass="text-foreground/90"
            meaning={ANILIST_TITLE_DEFAULT_MEANING}
          />
        </ul>
      </div>
    </section>
  );
}

function LegendEntry({
  swatch,
  swatchClass,
  meaning,
}: {
  swatch: string;
  swatchClass: string;
  meaning: string;
}) {
  return (
    <li className="flex items-baseline gap-3">
      <span className={cn("w-10 shrink-0 font-semibold", swatchClass)}>{swatch}</span>
      <span className="text-muted-foreground">{meaning}</span>
    </li>
  );
}
