import { useState, memo } from "react";
import { ListPlus, MoreVertical, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { playerctlApi } from "@/lib/player/api";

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

const MEDIA_EXT =
  /\.(mkv|mp4|webm|avi|mov|m4v|wmv|flv|ts|m2ts|mpg|mpeg|mp3|flac|m4a|aac|ogg|opus|wav)(\?.*)?$/i;

/**
 * Build an AniList/IMDb lookup string from a raw filename (no aniparse).
 * Strips extension and common release tags so resolve is less noisy.
 */
export function lookupQueryFromFilename(name: string): string {
  let s = (name || "").trim();
  if (!s) return "";
  s = s.replace(MEDIA_EXT, "");
  // [Group], (2024), {tags}
  s = s.replace(/\[.*?\]/g, " ");
  s = s.replace(/\{.*?\}/g, " ");
  s = s.replace(/\(\d{4}\)/g, " ");
  // resolution / codec tokens
  s = s.replace(
    /\b(1080p|720p|2160p|480p|4k|hevc|x264|x265|web-?dl|bluray|bdrip|aac|flac|opus|10bit|8bit)\b/gi,
    " ",
  );
  s = s.replace(/[._]+/g, " ");
  s = s.replace(/\s+/g, " ").trim();
  // trailing season S01 is noise for AniList; S2+ kept
  s = s.replace(/\s+S0*1\s*$/i, "").trim();
  return s;
}

/**
 * AniList / IMDb / optional Add next episode — shared by playlist rows and add dialog.
 * Does not include Edit path / Remove.
 */
export const MediaLinksMenu = memo(function MediaLinksMenu({
  label,
  anilistQuery,
  anilistUsername,
  /** When set (playlist row), add the episode after this number — not AniList progress. */
  afterEpisode,
  onAddPath,
  onEdit,
  onRemove,
  onResetSwipe,
  triggerClassName,
}: {
  /** Accessible name for the trigger (usually the filename or title). */
  label: string;
  anilistQuery: string;
  anilistUsername?: string;
  afterEpisode?: number | null;
  onAddPath?: (path: string) => boolean;
  onEdit?: () => void;
  onRemove?: () => void;
  onResetSwipe?: () => void;
  triggerClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const [anilistBusy, setAnilistBusy] = useState(false);
  const [imdbBusy, setImdbBusy] = useState(false);
  const [nextBusy, setNextBusy] = useState(false);

  const lookupQuery = () => {
    const q = (anilistQuery || "").trim();
    if (!q || q === "…" || q === "?") return null;
    return q;
  };

  const openAniList = async () => {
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
          toast(
            res.episode != null
              ? `Added episode ${res.episode}`
              : "Added next episode",
          );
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

  const showNext = Boolean((anilistUsername || "").trim() && onAddPath);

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
      {open ? (
        <DropdownMenuContent align="end" className="w-48">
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
          {onEdit ? (
            <DropdownMenuItem onSelect={onEdit} className="gap-2">
              <Pencil className="size-3.5" />
              Edit path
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
      ) : null}
    </DropdownMenu>
  );
});
