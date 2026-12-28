import { useId, useRef, useState, type KeyboardEvent } from "react";
import { ChaptersTab } from "@/components/player/info-panel/chapters-tab";
import { LogTab } from "@/components/player/info-panel/log-tab";
import { RoomTab } from "@/components/player/info-panel/room-tab";
import { SeriesTab } from "@/components/player/info-panel/series-tab";
import { TracksTab } from "@/components/player/info-panel/tracks-tab";
import { UpNextTab } from "@/components/player/info-panel/up-next-tab";
import { useChaptersIsEmpty } from "@/components/player/info-panel/use-chapters-is-empty";
import { useSeriesIsEmpty } from "@/components/player/info-panel/use-series-is-empty";
import { useUpNextIsEmpty } from "@/components/player/info-panel/use-up-next-is-empty";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import {
  infoTabs,
  resolveInfoTab,
  type InfoPanelLayout,
  type InfoTabId,
} from "@/lib/player/info-tabs";
import { loadPersistedSettings, persistSettings } from "@/lib/player/persisted-settings";
import { cn } from "@/lib/utils";

const ARROW_STEPS: Record<string, number> = {
  ArrowRight: 1,
  ArrowDown: 1,
  ArrowLeft: -1,
  ArrowUp: -1,
};

/**
 * Tabbed details next to the playback controls of the remote now-playing views,
 * and below the room panel of the host UI.
 * Only the active tab's content is mounted, so inactive tabs make no requests.
 * On the host, the panel takes the free height and its tab content scrolls;
 * in the remote views, the tab content grows the page or the wide column, which scrolls as a whole.
 * Only the log scrolls by itself there: on narrow pages, it fills the space above the pinned controls.
 */
export function InfoPanel({
  layout,
  anilistInfo,
  anilistLoggedIn,
  className,
}: {
  layout: InfoPanelLayout;
  anilistInfo: Record<string, AnilistRowInfo>;
  anilistLoggedIn: boolean;
  className?: string;
}) {
  // The stored choice survives a layout without it (Up next when wide) unchanged,
  // so that returning to the narrow layout restores it.
  const [choice, setChoice] = useState(() => loadPersistedSettings().nowPlayingTab);
  const tabs = infoTabs(layout);
  const tab = resolveInfoTab(layout, choice);
  const fillsHeight = layout === "host";
  const fillsPage = layout === "narrow" && tab === "log";
  const empty: Record<InfoTabId, boolean> = {
    "up-next": useUpNextIsEmpty(),
    series: useSeriesIsEmpty(anilistInfo),
    chapters: useChaptersIsEmpty(),
    room: false,
    tracks: false,
    log: false,
  };
  const tabRefs = useRef(new Map<InfoTabId, HTMLButtonElement>());
  const baseId = useId();
  const panelId = `${baseId}-panel`;

  const selectTab = (id: InfoTabId) => {
    if (id === tab) return;
    setChoice(id);
    persistSettings({ nowPlayingTab: id });
  };

  const onTabKeyDown = (event: KeyboardEvent) => {
    const step = ARROW_STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    const index = tabs.findIndex((t) => t.id === tab);
    const next = tabs[(index + step + tabs.length) % tabs.length];
    selectTab(next.id);
    tabRefs.current.get(next.id)?.focus();
  };

  const renderTab = () => {
    switch (tab) {
      case "up-next":
        return <UpNextTab anilistInfo={anilistInfo} anilistLoggedIn={anilistLoggedIn} />;
      case "series":
        return <SeriesTab anilistInfo={anilistInfo} anilistLoggedIn={anilistLoggedIn} />;
      case "chapters":
        return <ChaptersTab scrollToCurrent={fillsHeight} />;
      case "room":
        return <RoomTab />;
      case "tracks":
        return <TracksTab />;
      case "log":
        return <LogTab layout={layout} />;
    }
  };

  return (
    <div className={cn("flex flex-col", fillsHeight && "min-h-0 flex-1", fillsPage && "flex-1", className)}>
      <div
        role="tablist"
        aria-label="Now playing info"
        className="flex shrink-0 gap-3 border-b border-border sm:gap-5"
        onKeyDown={onTabKeyDown}
      >
        {tabs.map(({ id, label }) => {
          const selected = id === tab;
          return (
            <button
              key={id}
              ref={(el) => {
                if (el) tabRefs.current.set(id, el);
                else tabRefs.current.delete(id);
              }}
              id={`${baseId}-tab-${id}`}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls={panelId}
              tabIndex={selected ? 0 : -1}
              className={cn(
                "-mb-px border-b-2 py-2 text-sm whitespace-nowrap",
                selected
                  ? "border-foreground font-bold text-foreground"
                  : "border-transparent font-medium text-muted-foreground hover:text-foreground",
                empty[id] && !selected && "opacity-40",
              )}
              onClick={() => selectTab(id)}
            >
              {label}
            </button>
          );
        })}
      </div>
      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={`${baseId}-tab-${tab}`}
        // A column, so that the log can take the panel's height and scroll by itself.
        className={cn(fillsPage && "flex flex-1 flex-col", fillsHeight && "flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain")}
      >
        {renderTab()}
      </div>
    </div>
  );
}
