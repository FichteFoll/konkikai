import { useEffect, useState, type ComponentType, type MouseEvent } from "react";
import {
  CheckCheck,
  Download,
  Link2,
  ListEnd,
  ListPlus,
  ListStart,
  ListX,
  MoreVertical,
  Pencil,
  Play,
  Search,
  SeparatorHorizontal,
  ShieldPlus,
  Star,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { konkikaiApi } from "@/lib/player/api";
import { AnilistIcon } from "@/components/player/anilist-icon";
import { ListPlusEnd } from "@/components/player/list-plus-end-icon";
import {
  MenuGroup,
  PointMenuTrigger,
  SendToMenuItems,
  type MenuAnchor,
} from "@/components/player/menu-parts";
import { usePlaylistMenusGate } from "@/components/player/playlist/playlist-menus";
import { AnidbIcon, ImdbIcon, KeyframeIcon, MyAnimeListIcon } from "@/components/player/site-icons";
import {
  anidbSearchUrl,
  anilistMediaUrl,
  imdbRedirectPath,
  keyframeStaffSearchUrl,
  myAnimeListSearchUrl,
} from "@/lib/player/external-links";
import { handleExternalLinkClick } from "@/lib/player/open-external";
import { addEpisodeAfter, addNextFromAnilistList } from "@/lib/player/row-lookups";
import type { PathAdd } from "@/lib/player/playlist-edits";

type SiteLink = {
  /** Site name, the link's accessible name. */
  name: string;
  /** Hover text: the name, plus how konkikai finds the target. */
  tooltip: string;
  Icon: ComponentType<{ className?: string }>;
  href: string;
};

/** Sites that look the row's title up. */
function titleLookupLinks(query: string): SiteLink[] {
  const search = (
    name: string,
    Icon: SiteLink["Icon"],
    searchUrl: (query: string) => string,
  ): SiteLink => ({ name, tooltip: `${name} (search)`, Icon, href: searchUrl(query) });
  return [
    {
      name: "IMDb",
      tooltip: "IMDb (looked up when opened)",
      Icon: ImdbIcon,
      href: imdbRedirectPath(query),
    },
    search("AniDB", AnidbIcon, anidbSearchUrl),
    search("MyAnimeList", MyAnimeListIcon, myAnimeListSearchUrl),
    search("KeyFrame Staff List", KeyframeIcon, keyframeStaffSearchUrl),
  ];
}

/**
 * External sites as one row of icon links below the AniList entry,
 * which stays a full entry as the main integration and is reached by just moving down.
 * Each icon stays a menu item, so the arrow keys reach it and following it closes the menu.
 * A search icon in the menu's icon column marks the row as lookups,
 * and the 32 px buttons put the first site's icon in line with the entries' labels.
 * Lines like `DropdownMenuSeparator` set it apart from the entries around it;
 * borders instead of separator elements leave them out at the menu's ends.
 *
 * The menu (`w-52`) fits five of these icon buttons, so one more site still fits.
 * When a sixth site is added, the last slot of this row becomes an arrow
 * that expands the area downwards with rows of five, so 4 + 5 + 5 = 14 sites at most;
 * more than that needs another solution.
 * Letting each client enable and order the sites (persisted settings, Device tab)
 * would then decide which four stay in the first row.
 */
function SiteLinksRow({
  links,
  onFollow,
}: {
  links: SiteLink[];
  onFollow: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  return (
    <div className="-mx-1 flex items-center border-border pl-3.5 not-first:mt-1 not-first:border-t not-first:pt-1 not-last:mb-1 not-last:border-b not-last:pb-1">
      <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden />
      <div className="flex gap-1">
        {links.map(({ name, tooltip, Icon, href }) => (
          <DropdownMenuItem key={name} asChild className="size-8 justify-center p-0">
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={name}
              title={tooltip}
              onClick={onFollow}
              onAuxClick={onFollow}
            >
              <Icon />
            </a>
          </DropdownMenuItem>
        ))}
      </div>
    </div>
  );
}

/**
 * Row menu shared by playlist rows, the current item's menu and add-sheet files:
 * AniList link (only for a matched row), a row of title lookups on other sites (`SiteLinksRow`),
 * next-episode adds, plus matching, marking, scoring,
 * playing, downloads, trusting the domain, markers, moving between playlists,
 * editing and removal when their handlers are given.
 */
function MediaLinksMenuInner({
  label,
  anilistSource,
  imdbQuery,
  anilistMediaId,
  anilistUsername,
  afterEpisode,
  anilistNextRedundant = false,
  anilistNextEpisode,
  onAddPath,
  addsAtEnd = false,
  onAddMarker,
  onEdit,
  onFixMatch,
  markWatchedEpisode,
  onMarkWatched,
  onScore,
  editLabel = "Edit path",
  onRemove,
  onResetSwipe,
  triggerClassName,
  menuSideOffset,
  showLookups = true,
  missingLocal = false,
  sftpConfigured = false,
  partialLocal = false,
  sourceName = "",
  onDownload,
  untrustedDomain,
  onTrustDomain,
  playbackFirst = false,
  onQueue,
  onPlayNext,
  onPlayNow,
  moveTargets = [],
  onSendTo,
  onRemoveEverywhere,
  anchor,
  onClose,
  pageMenu = false,
}: {
  /** Accessible name for the trigger (usually the filename or title). */
  label: string;
  /** Playlist source (file name, path or URL) the next-episode entries resolve. */
  anilistSource?: string;
  /** Title the IMDb, AniDB, MyAnimeList and KeyFrame links look up. */
  imdbQuery: string;
  /** Post-relations AniList media id when known; the AniList link is hidden without it. */
  anilistMediaId?: number | null;
  anilistUsername?: string;
  /**
   * Episode of the playlist row the menu belongs to; `null` for a row without one,
   * which then offers neither next-episode entry. Omitted outside of the playlist.
   * Only gates "Add episode N+1" and supplies its number;
   * the backend picks the episode from `anilistSource`.
   */
  afterEpisode?: number | null;
  /** AniList's next episode is the row's own or the one after it: hides "Add next from AniList list". */
  anilistNextRedundant?: boolean;
  /** Episode "Add next from AniList list" adds, when known from the list status. */
  anilistNextEpisode?: number | null;
  onAddPath?: (path: string) => PathAdd;
  /** `onAddPath` adds at the end of the list instead of below the row. */
  addsAtEnd?: boolean;
  onAddMarker?: () => void;
  onEdit?: () => void;
  /** Open the dialog that corrects the AniList match of this entry's show. */
  onFixMatch?: () => void;
  /** Episode the "Mark ep N watched" item names. */
  markWatchedEpisode?: number;
  /** Set this row's AniList progress to `markWatchedEpisode`. */
  onMarkWatched?: () => void;
  /** Open the dialog that sets this entry's AniList score. */
  onScore?: () => void;
  editLabel?: string;
  onRemove?: () => void;
  onResetSwipe?: () => void;
  triggerClassName?: string;
  /** Gap between the trigger and the menu; the dropdown's default without it. */
  menuSideOffset?: number;
  /** Site links, next episode and Download; off for playlist marker rows. */
  showLookups?: boolean;
  /** Show Download when file is missing under media dirs */
  missingLocal?: boolean;
  /** SFTP host configured in settings; hides Download when false. */
  sftpConfigured?: boolean;
  /** Show Resume download instead of Download when the local file is a partial download */
  partialLocal?: boolean;
  /** Playlist source (filename) whose partial download Resume download continues */
  sourceName?: string;
  /** Open the picker for this entry's file. */
  onDownload?: () => void;
  /** Untrusted domain of this entry's URL, offered to be trusted with `onTrustDomain`. */
  untrustedDomain?: string | null;
  onTrustDomain?: () => void;
  /** Put "Queue", "Play next" and "Play now" above the AniList and site links instead of below them. */
  playbackFirst?: boolean;
  /** Play the row at the end of the playing row's region. */
  onQueue?: () => void;
  /** Play the row after the playing one. */
  onPlayNext?: () => void;
  /** Play the row now. */
  onPlayNow?: () => void;
  /** Sub-playlists "Move to ..." and "Copy to ..." offer; both are left out without any. */
  moveTargets?: readonly { id: string; name: string }[];
  onSendTo?: (to: string, copy: boolean) => void;
  /** "Remove everywhere": from this list and all sub-playlists. */
  onRemoveEverywhere?: () => void;
  /** Shows the menu, already open, at this point instead of a button that opens it. */
  anchor?: MenuAnchor;
  /** The menu at `anchor` was closed; it stays open until the caller stops rendering it. */
  onClose?: () => void;
  /**
   * Menu of the current item on the now-playing page: stays available while the playlist
   * sheet is closed, but still respects the brief suppress after a back gesture.
   */
  pageMenu?: boolean;
}) {
  const [buttonOpen, setButtonOpen] = useState(false);
  const gate = usePlaylistMenusGate();
  // Row menus need the sheet open; the now-playing menu only needs the post-close suppress.
  const permitted = gate.allowOpen && (pageMenu || gate.sheetOpen);
  const open = permitted && (anchor != null || buttonOpen);
  const setOpen = (next: boolean) => {
    if (next && !permitted) return;
    if (!anchor) setButtonOpen(next);
    else if (!next) onClose?.();
  };
  useEffect(() => {
    if (permitted) return;
    setButtonOpen(false);
    if (anchor) onClose?.();
  }, [permitted, anchor, onClose]);
  const [nextBusy, setNextBusy] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState(false);
  // Parent missingLocal is the same flag as the row's "missing" badge (basename under media dirs).
  // Never gate on display title — that produced false "missing" for every white row.
  // A partial whose remote path is unknown falls back to the picker.
  const showDownload =
    showLookups && Boolean(sftpConfigured) && (missingLocal || partialLocal);
  const showResume = showLookups && Boolean(sftpConfigured) && partialLocal;

  const resumePartial = async () => {
    if (!showResume || downloadBusy) return;
    const raw = (sourceName || "").trim();
    if (!raw) {
      toast.error("No playlist filename for this row");
      return;
    }
    const base = raw.replace(/\\/g, "/").split("/").pop() || raw;
    setDownloadBusy(true);
    try {
      const res = await konkikaiApi.ftpResumePartial(base);
      if (res.ok) {
        toast(`Resuming ${base}…`);
        window.dispatchEvent(new Event("konkikai-media-available"));
      } else if (res.error === "remote_unknown") {
        setOpen(false);
        onDownload?.();
      } else {
        toast.error(`Cannot resume download: ${res.error}`);
      }
    } catch {
      toast.error("Resume download failed");
    } finally {
      setDownloadBusy(false);
    }
  };

  const source = (anilistSource || "").trim();

  const lookupQuery = () => {
    const q = (imdbQuery || "").trim();
    if (!q || q === "…" || q === "?") return null;
    return q;
  };

  const query = lookupQuery();
  const anilistUrl =
    typeof anilistMediaId === "number" && anilistMediaId > 0
      ? anilistMediaUrl(anilistMediaId)
      : null;

  /**
   * Radix skips closing the menu when the click's default was prevented,
   * which `handleExternalLinkClick` does in host app mode, so close it here.
   */
  const followLink = (event: MouseEvent<HTMLAnchorElement>) => {
    handleExternalLinkClick(event);
    if (!event.defaultPrevented) return;
    setOpen(false);
  };

  const runAddNext = async (add: () => Promise<boolean>) => {
    if (!source || nextBusy) return;
    setNextBusy(true);
    try {
      if (await add()) setOpen(false);
    } finally {
      setNextBusy(false);
    }
  };

  const username = (anilistUsername || "").trim();
  const AddIcon = addsAtEnd ? ListPlusEnd : ListPlus;
  const atEnd = addsAtEnd ? " at end" : "";

  const playback = (
    <MenuGroup>
      {onQueue ? (
        <DropdownMenuItem onSelect={onQueue} className="gap-2">
          <ListEnd />
          Queue
        </DropdownMenuItem>
      ) : null}
      {onPlayNext ? (
        <DropdownMenuItem onSelect={onPlayNext} className="gap-2">
          <ListStart />
          Play next
        </DropdownMenuItem>
      ) : null}
      {onPlayNow ? (
        <DropdownMenuItem onSelect={onPlayNow} className="gap-2">
          <Play />
          Play now
        </DropdownMenuItem>
      ) : null}
    </MenuGroup>
  );

  return (
    <DropdownMenu open={open} onOpenChange={setOpen} modal={false}>
      {anchor ? (
        <PointMenuTrigger {...anchor} />
      ) : (
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={`Options for ${label}`}
            className={
              triggerClassName ??
              "inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-muted-foreground opacity-80 transition-opacity hover:bg-secondary hover:text-foreground data-[state=open]:bg-foreground data-[state=open]:text-background data-[state=open]:opacity-100"
            }
            onClick={(e) => e.stopPropagation()}
            onPointerDown={(e) => {
              e.stopPropagation();
              onResetSwipe?.();
            }}
            onPointerUp={(e) => e.stopPropagation()}
          >
            <MoreVertical className="size-4" />
          </button>
        </DropdownMenuTrigger>
      )}
      <DropdownMenuContent
        // An overlay of the selection: a row outside of it opens its own menu without clearing it.
        data-overlay
        align={anchor ? "start" : "end"}
        sideOffset={anchor ? 4 : menuSideOffset}
        // Scrolls where neither side of the trigger has room for all entries.
        className="max-h-(--radix-dropdown-menu-content-available-height) w-52 overflow-y-auto"
      >
        {playbackFirst ? playback : null}
        <MenuGroup>
          {showLookups ? (
            <>
              {anilistUrl ? (
                <DropdownMenuItem asChild className="gap-2">
                  <a
                    href={anilistUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={followLink}
                    onAuxClick={followLink}
                  >
                    <AnilistIcon />
                    AniList
                  </a>
                </DropdownMenuItem>
              ) : null}
              {query ? <SiteLinksRow links={titleLookupLinks(query)} onFollow={followLink} /> : null}
              {onFixMatch ? (
                <DropdownMenuItem onSelect={onFixMatch} className="gap-2">
                  <Link2 />
                  Fix AniList match
                </DropdownMenuItem>
              ) : null}
              {onMarkWatched ? (
                <DropdownMenuItem onSelect={onMarkWatched} className="gap-2">
                  <CheckCheck />
                  Mark ep {markWatchedEpisode} watched
                </DropdownMenuItem>
              ) : null}
              {onScore ? (
                <DropdownMenuItem onSelect={onScore} className="gap-2">
                  <Star />
                  Score
                </DropdownMenuItem>
              ) : null}
            </>
          ) : null}
        </MenuGroup>
        {playbackFirst ? null : playback}
        <MenuGroup>
          {showLookups && afterEpisode != null && onAddPath ? (
            <DropdownMenuItem
              disabled={nextBusy}
              onSelect={(e) => {
                e.preventDefault();
                void runAddNext(() => addEpisodeAfter({ source, onAddPath }));
              }}
              className="gap-2"
            >
              <AddIcon />
              {nextBusy ? "Next episode…" : `Add episode ${afterEpisode + 1}${atEnd}`}
            </DropdownMenuItem>
          ) : null}
          {showLookups && username && afterEpisode !== null && !anilistNextRedundant && onAddPath ? (
            <DropdownMenuItem
              disabled={nextBusy}
              onSelect={(e) => {
                e.preventDefault();
                void runAddNext(() => addNextFromAnilistList({ username, source, onAddPath }));
              }}
              className="gap-2"
            >
              <AddIcon />
              {nextBusy
                ? "Next episode…"
                : anilistNextEpisode != null
                  ? `Add episode ${anilistNextEpisode} (AniList)${atEnd}`
                  : "Add next from AniList list"}
            </DropdownMenuItem>
          ) : null}
          {showResume ? (
            <DropdownMenuItem
              disabled={downloadBusy}
              onSelect={(e) => {
                e.preventDefault();
                void resumePartial();
              }}
              className="gap-2"
            >
              <Download />
              {downloadBusy ? "Resume download…" : "Resume download"}
            </DropdownMenuItem>
          ) : showDownload && onDownload ? (
            <DropdownMenuItem onSelect={onDownload} className="gap-2">
              <Download />
              Download
            </DropdownMenuItem>
          ) : null}
          {untrustedDomain && onTrustDomain ? (
            <DropdownMenuItem onSelect={onTrustDomain} className="gap-2">
              <ShieldPlus />
              <span className="truncate">Trust {untrustedDomain}</span>
            </DropdownMenuItem>
          ) : null}
        </MenuGroup>
        <MenuGroup>
          {onAddMarker ? (
            <DropdownMenuItem onSelect={onAddMarker} className="gap-2">
              <SeparatorHorizontal />
              Add marker below
            </DropdownMenuItem>
          ) : null}
          {onSendTo && moveTargets.length > 0 ? (
            <SendToMenuItems targets={moveTargets} onSend={onSendTo} />
          ) : null}
          {onEdit ? (
            <DropdownMenuItem onSelect={onEdit} className="gap-2">
              <Pencil />
              {editLabel}
            </DropdownMenuItem>
          ) : null}
        </MenuGroup>
        <MenuGroup>
          {onRemove ? (
            <DropdownMenuItem
              onSelect={onRemove}
              className="gap-2 text-destructive focus:text-destructive"
            >
              <Trash2 />
              Remove
            </DropdownMenuItem>
          ) : null}
          {onRemoveEverywhere ? (
            <DropdownMenuItem
              onSelect={onRemoveEverywhere}
              className="gap-2 text-destructive focus:text-destructive"
            >
              <ListX />
              Remove everywhere
            </DropdownMenuItem>
          ) : null}
        </MenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export const MediaLinksMenu = MediaLinksMenuInner;
