import { useState } from "react";
import {
  CheckCheck,
  Download,
  Link2,
  ListPlus,
  MoreVertical,
  Pencil,
  SeparatorHorizontal,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { playerctlApi } from "@/lib/player/api";
import { lookupQueryFromFilename } from "@/lib/player/lookup-query";

export function AniListIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path d="M6.361 2.943 2.5 20.057h3.24l1.012-4.328h5.257l1.012 4.328h3.24L12.3 2.943H6.361zm3.062 9.764L10.8 7.12l1.377 5.587H9.423zM16.5 2.943V20.057h3V2.943h-3z" />
    </svg>
  );
}

function ImdbIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path d="M2.5 5.5h3.2l.9 7.1.9-7.1h3.1v13h-2.3v-9.2l-1.2 9.2H5.8L4.6 9.3v9.2H2.5v-13zm12.2 0h2.3c2.4 0 4 1.3 4 3.7v5.6c0 2.4-1.6 3.7-4 3.7h-2.3v-13zm2.3 2.1v8.8c1.1 0 1.8-.6 1.8-1.8V9.4c0-1.2-.7-1.8-1.8-1.8z" />
    </svg>
  );
}

/**
 * AniList / IMDb / optional Add next episode — shared by playlist rows and add dialog.
 * Does not include Edit path (or Rename group) / Remove.
 */
function MediaLinksMenuInner({
  label,
  anilistQuery,
  anilistMediaId,
  anilistUsername,
  /** When set (playlist row), add the episode after this number — not AniList progress. */
  afterEpisode,
  onAddPath,
  onAddMarker,
  onEdit,
  onFixMatch,
  markWatchedEpisode,
  onMarkWatched,
  editLabel = "Edit path",
  onRemove,
  onResetSwipe,
  triggerClassName,
  showLookups = true,
  missingLocal = false,
  sourceName = "",
}: {
  /** Accessible name for the trigger (usually the filename or title). */
  label: string;
  anilistQuery: string;
  /** Post-relations AniList media id when known. */
  anilistMediaId?: number | null;
  anilistUsername?: string;
  afterEpisode?: number | null;
  onAddPath?: (path: string) => boolean;
  onAddMarker?: () => void;
  onEdit?: () => void;
  /** Open the dialog that corrects the AniList match of this entry's show. */
  onFixMatch?: () => void;
  /** Episode the "Mark ep N watched" item names. */
  markWatchedEpisode?: number;
  /** Set this row's AniList progress to `markWatchedEpisode`. */
  onMarkWatched?: () => void;
  editLabel?: string;
  onRemove?: () => void;
  onResetSwipe?: () => void;
  triggerClassName?: string;
  /** AniList, IMDb, next episode and Download; off for playlist marker rows. */
  showLookups?: boolean;
  /** Show Download when file is missing under media dirs */
  missingLocal?: boolean;
  /** Playlist source (filename) used for parse + search */
  sourceName?: string;
}) {
  const [open, setOpen] = useState(false);
  const [anilistBusy, setAnilistBusy] = useState(false);
  const [imdbBusy, setImdbBusy] = useState(false);
  const [nextBusy, setNextBusy] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState(false);
  // Parent missingLocal is the same flag as underline-red (basename under media dirs).
  // Never gate on display title — that produced false "missing" for every white row.
  const showDownload = showLookups && Boolean(missingLocal);

  const downloadMissing = async () => {
    if (!showDownload || downloadBusy) return;
    // Always use playlist source (filename), never display title
    const raw = (sourceName || "").trim();
    if (!raw) {
      toast.error("No playlist filename for this row");
      return;
    }
    setDownloadBusy(true);
    try {
      const base = raw.replace(/\\/g, "/").split("/").pop() || raw;
      let series = "";
      let ep: string | null = null;
      try {
        const parsed = await playerctlApi.parseMedia(base);
        const p = parsed?.parsed as Record<string, unknown> | undefined;
        if (p) {
          series = String(p.anime_title || p.title || p.anime_title_romaji || "").trim() || "";
          const en = p.episode_number ?? p.episode;
          if (en != null && String(en).trim()) ep = String(en).trim();
        }
      } catch {
        /* fall through */
      }
      if (!series) {
        series = lookupQueryFromFilename(base);
      }
      // Match what works manually: "series title N"
      const q = ep != null ? `${series} ${ep}`.trim() : series;
      if (!q) {
        toast.error("Could not parse a search title from this item");
        return;
      }
      toast.message(`Searching for “${q}”…`);
      const res = await playerctlApi.ftpSearch(q);
      const hits = Array.isArray(res?.results) ? res.results : [];
      if (!res?.ok || hits.length === 0) {
        toast.error(res?.message || res?.error || "No search results");
        return;
      }
      const VIDEO_EXT = /\.(mkv|mp4|avi|webm|mov|m4v|ts|m2ts|wmv|flv)$/i;
      const seriesTokens = series
        .toLowerCase()
        .split(/\s+/)
        .filter((tok) => tok.length > 2);
      const epStr = ep;
      const scored = hits
        .map((h) => {
          const path = `${h.path || ""}`;
          const name = `${h.name || path}`.toLowerCase();
          const full = `${name} ${path}`.toLowerCase();
          // Reject non-video (e.g. .nfo pack files)
          if (!VIDEO_EXT.test(path) && !VIDEO_EXT.test(h.name || "")) {
            return { h, score: -1 };
          }
          let score = 0;
          for (const tok of seriesTokens) {
            if (full.includes(tok)) score += 1;
          }
          if (epStr) {
            const epRe = new RegExp(
              `(?:^|[^0-9])0*${epStr.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:[^0-9]|$)`,
            );
            // Prefer explicit Ep N / E0N patterns
            const epLabel = new RegExp(
              `(?:ep(?:isode)?\\s*|e)\\s*0*${epStr.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:[^0-9]|$)`,
              "i",
            );
            if (epLabel.test(full)) score += 5;
            else if (epRe.test(full)) score += 3;
            else score -= 10; // have episode number but hit does not — discard
          }
          return { h, score };
        })
        .filter((x) => x.score > 0);
      scored.sort((a, b) => b.score - a.score);
      const best = scored[0];
      if (!best) {
        toast.error(ep ? `No video match for episode ${ep}` : "No video search results");
        return;
      }
      const path = best.h.path || best.h.name;
      if (!path) {
        toast.error("Search hit had no path");
        return;
      }
      toast.message(`Downloading ${best.h.name || path}…`);
      const dl = await playerctlApi.ftpDownload(path);
      if (dl?.ok) {
        toast.success(dl.message || `Queued: ${dl.name || path}`);
        window.dispatchEvent(new Event("simulplay-media-available"));
      } else {
        toast.error(dl?.message || dl?.error || "Download failed");
      }
    } catch {
      toast.error("Download failed");
    } finally {
      setDownloadBusy(false);
    }
  };

  const lookupQuery = () => {
    const q = (anilistQuery || "").trim();
    if (!q || q === "…" || q === "?") return null;
    return q;
  };

  const openAniList = async () => {
    // Prefer the matched (relations-redirected) id so multi-cour shows open
    // the right season, not a title search that lands on season 1.
    if (typeof anilistMediaId === "number" && anilistMediaId > 0) {
      window.open(`https://anilist.co/anime/${anilistMediaId}/`, "_blank", "noopener,noreferrer");
      return;
    }
    const q = lookupQuery();
    if (!q || anilistBusy) return;
    setAnilistBusy(true);
    try {
      const res = await playerctlApi.anilistResolve(q);
      if (res?.url) {
        window.open(res.url, "_blank", "noopener,noreferrer");
      } else {
        toast.error("Could not open AniList");
      }
    } catch {
      const fallback = `https://anilist.co/search/anime?search=${encodeURIComponent(q)}`;
      window.open(fallback, "_blank", "noopener,noreferrer");
    } finally {
      setAnilistBusy(false);
    }
  };

  const openImdb = async () => {
    const q = lookupQuery();
    if (!q || imdbBusy) return;
    setImdbBusy(true);
    try {
      const res = await playerctlApi.imdbResolve(q);
      if (res?.url) {
        window.open(res.url, "_blank", "noopener,noreferrer");
      } else {
        toast.error("Could not open IMDb");
      }
    } catch {
      const fallback = `https://www.imdb.com/find/?q=${encodeURIComponent(q)}&s=tt`;
      window.open(fallback, "_blank", "noopener,noreferrer");
    } finally {
      setImdbBusy(false);
    }
  };

  const addNextEpisode = async () => {
    const q = lookupQuery();
    const user = (anilistUsername || "").trim();
    if (!user || !q || nextBusy || !onAddPath) return;
    setNextBusy(true);
    try {
      const res = await playerctlApi.anilistNextEpisode(user, q);
      if (res?.ok && res.name) {
        const ok = onAddPath(res.name);
        if (ok) {
          toast(res.episode != null ? `Added episode ${res.episode}` : "Added next episode");
          setOpen(false);
        } else {
          toast.error(
            res.episode != null
              ? `Episode ${res.episode} is already in the playlist`
              : "Already in playlist",
          );
        }
      } else {
        toast.error(res?.message || "Could not find next episode");
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Next episode lookup failed");
    } finally {
      setNextBusy(false);
    }
  };

  const showNext = showLookups && Boolean((anilistUsername || "").trim() && onAddPath);

  return (
    <DropdownMenu open={open} onOpenChange={setOpen} modal={false}>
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
      <DropdownMenuContent align="end" className="w-48">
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
              <AniListIcon className="size-3.5 shrink-0" />
              {anilistBusy ? "AniList…" : "AniList"}
            </DropdownMenuItem>
            <DropdownMenuItem
              disabled={imdbBusy}
              onSelect={(e) => {
                e.preventDefault();
                void openImdb();
              }}
              className="gap-2"
            >
              <ImdbIcon className="size-3.5 shrink-0" />
              {imdbBusy ? "IMDb…" : "IMDb"}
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
          </>
        ) : null}
        {showNext ? (
          <DropdownMenuItem
            disabled={nextBusy}
            onSelect={(e) => {
              e.preventDefault();
              void addNextEpisode();
            }}
            className="gap-2"
          >
            <ListPlus className="size-3.5 shrink-0" />
            {nextBusy ? "Next episode…" : "Add next episode"}
          </DropdownMenuItem>
        ) : null}
        {showDownload ? (
          <DropdownMenuItem
            disabled={downloadBusy}
            onSelect={(e) => {
              e.preventDefault();
              void downloadMissing();
            }}
            className="gap-2"
          >
            <Download className="size-3.5 shrink-0" />
            {downloadBusy ? "Download…" : "Download"}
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
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export const MediaLinksMenu = MediaLinksMenuInner;
