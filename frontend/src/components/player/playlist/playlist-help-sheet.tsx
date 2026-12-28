import { useState, type ReactNode } from "react";
import { GripVertical } from "lucide-react";
import { TabbedSheetContent } from "@/components/player/tabbed-sheet";
import { Sheet } from "@/components/ui/sheet";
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

const HELP_TABS = [
  { id: "touch", label: "Touch" },
  { id: "desktop", label: "Mouse and keyboard" },
  { id: "anilist", label: "AniList" },
] as const;

type HelpTabId = (typeof HELP_TABS)[number]["id"];

// The lists for touch and mouse share their order, so that they are easy to compare.

const PLAY_ROW_EFFECT = "Plays it. In a sub-playlist, asks how to add it to the room's playlist.";
const DRAG_GRIP_EFFECT =
  "Moves the row, a group with its rows, or the whole selection. Drop on a group's name to append to the group.";
const CANCEL_DRAG_EFFECT = "Cancels the drag.";
const COPY_ROW_EFFECT =
  "Copies its title and episode. In multi-select, selects all rows from the last selected one to this one.";
const LEAVE_SELECTION_EFFECT = "Leaves multi-select.";

function touchHelp(swipes: Record<SwipeDirection, SwipeActionId>): HelpEntry[] {
  const swipeEntries: HelpEntry[] = [];
  if (swipes.left !== "none") {
    swipeEntries.push({ gesture: "Swipe left", effect: swipeActionHelp(swipes.left) });
  }
  if (swipes.right !== "none") {
    swipeEntries.push({ gesture: "Swipe right", effect: swipeActionHelp(swipes.right) });
  }
  return [
    { gesture: "Double-tap a row", effect: PLAY_ROW_EFFECT },
    { gesture: "⋮ button", effect: "Opens the row's menu." },
    ...swipeEntries,
    { gesture: "Drag the grip", effect: DRAG_GRIP_EFFECT },
    { gesture: 'Drop on "Drop here to cancel"', effect: CANCEL_DRAG_EFFECT },
    {
      gesture: "Long-press the grip",
      effect: "Starts multi-select. Tap rows to add or remove them.",
    },
    { gesture: "Long-press a row", effect: COPY_ROW_EFFECT },
    { gesture: "Tap outside the playlist", effect: LEAVE_SELECTION_EFFECT },
  ];
}

const MOUSE_HELP: HelpEntry[] = [
  { gesture: "Double-click a row", effect: PLAY_ROW_EFFECT },
  { gesture: "Right-click a row", effect: "Opens the menu of the row or of the selection." },
  { gesture: "Drag the grip", effect: DRAG_GRIP_EFFECT },
  { gesture: 'Esc, or drop on "Drop here to cancel"', effect: CANCEL_DRAG_EFFECT },
  {
    gesture: "Shift+click a row",
    effect: "Starts multi-select, or extends it to this row. Click rows to add or remove them.",
  },
  { gesture: "Long-press a row", effect: COPY_ROW_EFFECT },
  { gesture: "Click outside the playlist", effect: LEAVE_SELECTION_EFFECT },
];

const KEYBOARD_HELP: HelpEntry[] = [
  { gesture: "Space", effect: "Plays or pauses." },
  { gesture: "← / →", effect: "Seeks back or forward." },
  { gesture: "↑ / ↓", effect: "Raises or lowers the volume." },
  { gesture: "M", effect: "Mutes or unmutes." },
  { gesture: "N / P", effect: "Next or previous chapter, or playlist item if there is none." },
  { gesture: "Del", effect: "Removes the selected rows." },
  { gesture: "Ctrl+F / Cmd+F", effect: "Filters the playlist." },
  { gesture: "?", effect: "Opens this help." },
];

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
      <PlaylistHelpContent onClose={closePlaylistHelp} />
    </Sheet>
  );
}

function PlaylistHelpContent({ onClose }: { onClose: () => void }) {
  // Mounted per opening, so the first tab follows the current pointer each time.
  const [tab, setTab] = useState<HelpTabId>(() => (prefersTouch() ? "touch" : "desktop"));

  return (
    <TabbedSheetContent
      title="Playlist help"
      closeLabel="Close help"
      tabsLabel="Help sections"
      tabs={HELP_TABS}
      active={tab}
      onSelect={setTab}
      onClose={onClose}
    >
      <ActiveHelp tab={tab} />
    </TabbedSheetContent>
  );
}

function ActiveHelp({ tab }: { tab: HelpTabId }) {
  const swipeLeft = usePlayerStore((s) => s.swipeLeft);
  const swipeRight = usePlayerStore((s) => s.swipeRight);

  switch (tab) {
    case "touch":
      return <HelpList entries={touchHelp({ left: swipeLeft, right: swipeRight })} />;
    case "desktop":
      return (
        <div className="space-y-5">
          <section className="space-y-2">
            <HelpHeading>Mouse</HelpHeading>
            <HelpList entries={MOUSE_HELP} />
          </section>
          <section className="space-y-2">
            <HelpHeading>Keyboard</HelpHeading>
            <HelpList entries={KEYBOARD_HELP} />
          </section>
        </div>
      );
    case "anilist":
      return <AnilistLegend />;
  }
}

function HelpHeading({ children }: { children: ReactNode }) {
  return <h3 className="text-xs font-medium text-muted-foreground">{children}</h3>;
}

function HelpList({ entries }: { entries: HelpEntry[] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[minmax(0,12rem)_minmax(0,48rem)] lg:grid-cols-[17rem_minmax(0,48rem)] sm:gap-y-2">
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
    <div className="space-y-4">
      <div className="space-y-1">
        <HelpHeading>Colors of episode numbers</HelpHeading>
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
        <HelpHeading>Colors of grips (show status)</HelpHeading>
        <ul className="space-y-1 text-sm">
          {TITLE_TONES.map((tone) => (
            <LegendEntry
              key={tone}
              swatch={<GripSwatch className={ANILIST_TONE_CLASS[tone]} />}
              meaning={ANILIST_TITLE_TONE_MEANING[tone]}
            />
          ))}
          <LegendEntry swatch={<GripSwatch />} meaning={ANILIST_TITLE_DEFAULT_MEANING} />
        </ul>
      </div>
    </div>
  );
}

/** The drag handle of a playlist row; without a class, the plain one of a show you are watching. */
function GripSwatch({ className }: { className?: string }) {
  return (
    <GripVertical
      className={cn("inline-block size-4 align-text-bottom text-muted-foreground", className)}
      aria-hidden
    />
  );
}

function LegendEntry({
  swatch,
  swatchClass,
  meaning,
}: {
  swatch: ReactNode;
  swatchClass?: string;
  meaning: string;
}) {
  return (
    <li className="flex items-baseline gap-3">
      <span className={cn("w-10 shrink-0 font-semibold", swatchClass)}>{swatch}</span>
      <span className="text-muted-foreground">{meaning}</span>
    </li>
  );
}
