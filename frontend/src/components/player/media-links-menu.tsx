import { useState, type MouseEvent } from "react";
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
import { AnidbIcon, ImdbIcon, KeyframeIcon, MyAnimeListIcon } from "@/components/player/site-icons";
import {
  anidbSearchUrl,
  imdbRedirectPath,
  keyframeStaffSearchUrl,
  myAnimeListSearchUrl,
} from "@/lib/player/external-links";
import { handleExternalLinkClick } from "@/lib/player/open-external";
import { addEpisodeAfter, addNextFromAnilistList, openAnilistPage } from "@/lib/player/row-lookups";
import type { PathAdd } from "@/lib/player/playlist-edits";

/**
 * Row menu shared by playlist rows, the current item's menu and add-sheet files:
 * AniList lookup (top-level), IMDb / AniDB / MAL / KeyFrame links under an in-place
 * More panel, next-episode adds, plus matching, marking, scoring, downloads, trusting the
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

  const query = lookupQuery();

  /**
   * Radix skips closing the menu when the click's default was prevented,
   * which `handleExternalLinkClick` does in host app mode, so close it here,
   * back on the main panel as `onOpenChange` would leave it.
   */
  const followLink = (event: MouseEvent<HTMLAnchorElement>) => {
    handleExternalLinkClick(event);
    if (!event.defaultPrevented) return;
    setOpen(false);
    setMoreOpen(false);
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
            <DropdownMenuItem asChild disabled={!query} className="gap-2">
              <a
                href={query ? imdbRedirectPath(query) : undefined}
                target="_blank"
                rel="noopener noreferrer"
                onClick={followLink}
                onAuxClick={followLink}
              >
                <ImdbIcon />
                IMDb
              </a>
            </DropdownMenuItem>
            <DropdownMenuItem asChild disabled={!query} className="gap-2">
              <a
                href={query ? anidbSearchUrl(query) : undefined}
                target="_blank"
                rel="noopener noreferrer"
                onClick={followLink}
                onAuxClick={followLink}
              >
                <AnidbIcon />
                AniDB
              </a>
            </DropdownMenuItem>
            <DropdownMenuItem asChild disabled={!query} className="gap-2">
              <a
                href={query ? myAnimeListSearchUrl(query) : undefined}
                target="_blank"
                rel="noopener noreferrer"
                onClick={followLink}
                onAuxClick={followLink}
              >
                <MyAnimeListIcon />
                MyAnimeList
              </a>
            </DropdownMenuItem>
            <DropdownMenuItem asChild disabled={!query} className="gap-2">
              <a
                href={query ? keyframeStaffSearchUrl(query) : undefined}
                target="_blank"
                rel="noopener noreferrer"
                onClick={followLink}
                onAuxClick={followLink}
              >
                <KeyframeIcon />
                KeyFrame Staff
              </a>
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
