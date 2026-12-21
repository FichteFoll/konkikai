import { useState } from "react";
import {
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Download,
  Link2,
  ListPlus,
  MoreVertical,
  Pencil,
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
import { openExternal } from "@/lib/player/open-external";
import { addEpisodeAfter, addNextFromAnilistList, openAnilistPage } from "@/lib/player/row-lookups";
import type { PathAdd } from "@/lib/player/playlist-edits";

function ImdbIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path d="M2.5 5.5h3.2l.9 7.1.9-7.1h3.1v13h-2.3v-9.2l-1.2 9.2H5.8L4.6 9.3v9.2H2.5v-13zm12.2 0h2.3c2.4 0 4 1.3 4 3.7v5.6c0 2.4-1.6 3.7-4 3.7h-2.3v-13zm2.3 2.1v8.8c1.1 0 1.8-.6 1.8-1.8V9.4c0-1.2-.7-1.8-1.8-1.8z" />
    </svg>
  );
}

/** AniDB wordmark: "ani" over "db", as on anidb.net. */
function AnidbIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <text
        x="12"
        y="10.5"
        textAnchor="middle"
        fontSize="9"
        fontWeight="700"
        fontFamily="system-ui, sans-serif"
        letterSpacing="-0.04em"
      >
        ani
      </text>
      <text
        x="12"
        y="19.5"
        textAnchor="middle"
        fontSize="9"
        fontWeight="700"
        fontFamily="system-ui, sans-serif"
        letterSpacing="-0.04em"
      >
        db
      </text>
    </svg>
  );
}

/** AniDB is captcha-gated; open the title search page in the browser. */
function anidbSearchUrl(query: string): string {
  return `https://anidb.net/perl-bin/animedb.pl?show=animelist&adb.search=${encodeURIComponent(query)}`;
}

/** MyAnimeList wordmark letters, as on the site favicon / app icon. */
function MyAnimeListIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <text
        x="12"
        y="16.5"
        textAnchor="middle"
        fontSize="9"
        fontWeight="800"
        fontFamily="system-ui, sans-serif"
        letterSpacing="-0.06em"
      >
        MAL
      </text>
    </svg>
  );
}

function myAnimeListSearchUrl(query: string): string {
  return `https://myanimelist.net/anime.php?cat=anime&q=${encodeURIComponent(query)}`;
}

/**
 * KeyFrame Staff List mark: a keyframe diamond with KF monogram.
 * No official public logo; this echoes the "keyframe" idea without copying their Discord icon.
 */
function KeyframeIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path
        fillRule="evenodd"
        d="M12 2.5 21.5 12 12 21.5 2.5 12 12 2.5Zm0 3.2L5.7 12 12 18.3 18.3 12 12 5.7Z"
        clipRule="evenodd"
        opacity="0.35"
      />
      <text
        x="12"
        y="15.2"
        textAnchor="middle"
        fontSize="7.5"
        fontWeight="800"
        fontFamily="system-ui, sans-serif"
        letterSpacing="-0.05em"
      >
        KF
      </text>
    </svg>
  );
}

/** Staff-list search with the title pre-filled (captcha-gated, fine in the browser). */
function keyframeStaffSearchUrl(query: string): string {
  const q = encodeURIComponent(query);
  return `https://keyframe-staff-list.com/staff-lists?q=${q}&sort=lastModified_-1`;
}

/**
 * Row menu shared by playlist rows, the current item's menu and add-sheet files:
 * AniList lookup (top-level), IMDb / AniDB / MAL / KeyFrame under an in-place More
 * panel, next-episode adds, plus matching, marking, scoring, downloads, trusting the
 * domain, markers, editing and removal when their handlers are given.
 */
function MediaLinksMenuInner({
  label,
  anilistSource,
  imdbQuery,
  anilistMediaId,
  anilistUsername,
  afterEpisode,
  anilistNextFollows = false,
  anilistNextEpisode,
  onAddPath,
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
  showLookups = true,
  missingLocal = false,
  sftpConfigured = false,
  partialLocal = false,
  sourceName = "",
  onDownload,
  untrustedDomain,
  onTrustDomain,
}: {
  /** Accessible name for the trigger (usually the filename or title). */
  label: string;
  /** Playlist source (file name, path or URL) all AniList lookups resolve. */
  anilistSource?: string;
  /** Title for IMDb / AniDB / MAL / KeyFrame lookups under More. */
  imdbQuery: string;
  /** Post-relations AniList media id when known. */
  anilistMediaId?: number | null;
  anilistUsername?: string;
  /**
   * Episode of the playlist row the menu belongs to; `null` for a row without one,
   * which then offers neither next-episode entry. Omitted outside of the playlist.
   * Only gates "Add episode N+1" and supplies its number;
   * the backend picks the episode from `anilistSource`.
   */
  afterEpisode?: number | null;
  /** AniList's next episode is the one after `afterEpisode`: hides "Add next from AniList list". */
  anilistNextFollows?: boolean;
  /** Episode "Add next from AniList list" adds, when known from the list status. */
  anilistNextEpisode?: number | null;
  onAddPath?: (path: string) => PathAdd;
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
  /** AniList, More (IMDb…), next episode and Download; off for playlist marker rows. */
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
}) {
  const [open, setOpen] = useState(false);
  /** In-place More panel: nested submenus clip off-screen on mobile. */
  const [moreOpen, setMoreOpen] = useState(false);
  const [anilistBusy, setAnilistBusy] = useState(false);
  const [imdbBusy, setImdbBusy] = useState(false);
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

  const openAniList = async () => {
    if (typeof anilistMediaId === "number" && anilistMediaId > 0) {
      // No await before window.open, so popup blockers allow it.
      void openAnilistPage({ mediaId: anilistMediaId, source });
      return;
    }
    if (!source || anilistBusy) return;
    setAnilistBusy(true);
    try {
      await openAnilistPage({ source });
    } finally {
      setAnilistBusy(false);
    }
  };

  const openImdb = async () => {
    const q = lookupQuery();
    if (!q || imdbBusy) return;
    setImdbBusy(true);
    try {
      const res = await konkikaiApi.imdbResolve(q);
      if (res?.url) {
        await openExternal(res.url);
      } else {
        toast.error("Could not open IMDb");
      }
    } catch {
      const fallback = `https://www.imdb.com/find/?q=${encodeURIComponent(q)}&s=tt`;
      await openExternal(fallback);
    } finally {
      setImdbBusy(false);
    }
  };

  const openAnidb = async () => {
    const q = lookupQuery();
    if (!q) return;
    await openExternal(anidbSearchUrl(q));
  };

  const openMyAnimeList = async () => {
    const q = lookupQuery();
    if (!q) return;
    await openExternal(myAnimeListSearchUrl(q));
  };

  const openKeyframe = async () => {
    const q = lookupQuery();
    if (!q) return;
    await openExternal(keyframeStaffSearchUrl(q));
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

  return (
    <DropdownMenu
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setMoreOpen(false);
      }}
      modal={false}
    >
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={`Options for ${label}`}
          className={
            triggerClassName ??
            "inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-muted-foreground opacity-80 transition-opacity hover:bg-secondary hover:text-foreground"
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
      <DropdownMenuContent align="end" className="w-52">
        {moreOpen ? (
          <>
            <DropdownMenuItem
              onSelect={(e) => {
                e.preventDefault();
                setMoreOpen(false);
              }}
              className="gap-2 text-muted-foreground"
            >
              <ChevronLeft className="size-3.5 shrink-0" />
              Back
            </DropdownMenuItem>
            <DropdownMenuItem
              disabled={imdbBusy || !lookupQuery()}
              onSelect={(e) => {
                e.preventDefault();
                void openImdb();
              }}
              className="gap-2"
            >
              <ImdbIcon className="size-3.5 shrink-0" />
              {imdbBusy ? "IMDb…" : "IMDb"}
            </DropdownMenuItem>
            <DropdownMenuItem
              disabled={!lookupQuery()}
              onSelect={(e) => {
                e.preventDefault();
                void openAnidb();
              }}
              className="gap-2"
            >
              <AnidbIcon className="size-3.5 shrink-0" />
              AniDB
            </DropdownMenuItem>
            <DropdownMenuItem
              disabled={!lookupQuery()}
              onSelect={(e) => {
                e.preventDefault();
                void openMyAnimeList();
              }}
              className="gap-2"
            >
              <MyAnimeListIcon className="size-3.5 shrink-0" />
              MyAnimeList
            </DropdownMenuItem>
            <DropdownMenuItem
              disabled={!lookupQuery()}
              onSelect={(e) => {
                e.preventDefault();
                void openKeyframe();
              }}
              className="gap-2"
            >
              <KeyframeIcon className="size-3.5 shrink-0" />
              KeyFrame Staff
            </DropdownMenuItem>
          </>
        ) : (
          <>
            {showLookups ? (
              <>
                <DropdownMenuItem
                  disabled={anilistBusy}
                  onSelect={(e) => {
                    e.preventDefault();
                    void openAniList();
                  }}
                  className="gap-2"
                >
                  <AnilistIcon />
                  {anilistBusy ? "AniList…" : "AniList"}
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={(e) => {
                    e.preventDefault();
                    setMoreOpen(true);
                  }}
                  className="gap-2"
                >
                  More
                  <ChevronRight className="ml-auto size-3.5 shrink-0 opacity-70" />
                </DropdownMenuItem>
                {onFixMatch ? (
                  <DropdownMenuItem onSelect={onFixMatch} className="gap-2">
                    <Link2 className="size-3.5 shrink-0" />
                    Fix AniList match
                  </DropdownMenuItem>
                ) : null}
                {onMarkWatched ? (
                  <DropdownMenuItem onSelect={onMarkWatched} className="gap-2">
                    <CheckCheck className="size-3.5 shrink-0" />
                    Mark ep {markWatchedEpisode} watched
                  </DropdownMenuItem>
                ) : null}
                {onScore ? (
                  <DropdownMenuItem onSelect={onScore} className="gap-2">
                    <Star className="size-3.5 shrink-0" />
                    Score
                  </DropdownMenuItem>
                ) : null}
              </>
            ) : null}
            {showLookups && afterEpisode != null && onAddPath ? (
              <DropdownMenuItem
                disabled={nextBusy}
                onSelect={(e) => {
                  e.preventDefault();
                  void runAddNext(() => addEpisodeAfter({ source, onAddPath }));
                }}
                className="gap-2"
              >
                <ListPlus className="size-3.5 shrink-0" />
                {nextBusy ? "Next episode…" : `Add episode ${afterEpisode + 1}`}
              </DropdownMenuItem>
            ) : null}
            {showLookups && username && afterEpisode !== null && !anilistNextFollows && onAddPath ? (
              <DropdownMenuItem
                disabled={nextBusy}
                onSelect={(e) => {
                  e.preventDefault();
                  void runAddNext(() => addNextFromAnilistList({ username, source, onAddPath }));
                }}
                className="gap-2"
              >
                <ListPlus className="size-3.5 shrink-0" />
                {nextBusy
                  ? "Next episode…"
                  : anilistNextEpisode != null
                    ? `Add episode ${anilistNextEpisode} (AniList)`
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
                <Download className="size-3.5 shrink-0" />
                {downloadBusy ? "Resume download…" : "Resume download"}
              </DropdownMenuItem>
            ) : showDownload && onDownload ? (
              <DropdownMenuItem onSelect={onDownload} className="gap-2">
                <Download className="size-3.5 shrink-0" />
                Download
              </DropdownMenuItem>
            ) : null}
            {untrustedDomain && onTrustDomain ? (
              <DropdownMenuItem onSelect={onTrustDomain} className="gap-2">
                <ShieldPlus className="size-3.5 shrink-0" />
                <span className="truncate">Trust {untrustedDomain}</span>
              </DropdownMenuItem>
            ) : null}
            {onAddMarker ? (
              <DropdownMenuItem onSelect={onAddMarker} className="gap-2">
                <SeparatorHorizontal className="size-3.5" />
                Add marker below
              </DropdownMenuItem>
            ) : null}
            {onEdit ? (
              <DropdownMenuItem onSelect={onEdit} className="gap-2">
                <Pencil className="size-3.5" />
                {editLabel}
              </DropdownMenuItem>
            ) : null}
            {onRemove ? (
              <DropdownMenuItem
                onSelect={onRemove}
                className="gap-2 text-destructive focus:text-destructive"
              >
                <Trash2 className="size-3.5" />
                Remove
              </DropdownMenuItem>
            ) : null}
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export const MediaLinksMenu = MediaLinksMenuInner;
