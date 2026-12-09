import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { toast } from "sonner";
import { AnilistMediaCard } from "@/components/player/anilist/media-card";
import { ShowPicker, type ShowPick } from "@/components/player/add-sheet/show-picker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { konkikaiApi, type AnilistSearchCard } from "@/lib/player/api";
import { parseAnilistRef, type AnilistRef } from "@/lib/player/anilist-ref";
import type { MediaItem } from "@/lib/player/types";
import { useFtpConfigured } from "@/lib/player/use-ftp-configured";

const SEARCH_DEBOUNCE_MS = 600;
const MIN_QUERY_LENGTH = 3;

type LookupRef = Exclude<AnilistRef, { kind: "empty" }>;

function lookupRef(input: string): LookupRef | null {
  const ref = parseAnilistRef(input);
  if (ref.kind === "empty") return null;
  if (ref.kind === "search" && ref.query.length < MIN_QUERY_LENGTH) return null;
  return ref;
}

function failureMessage(error: string | undefined, rateLimitedFor: number | undefined): string {
  if (error !== "rate_limited") return "AniList is unreachable";
  const seconds = Math.max(1, Math.ceil(rateLimitedFor ?? 0));
  return `AniList is rate limiting requests, try again in ${seconds} s`;
}

/** Search one AniList show and add episode files from disk (or SFTP filenames). */
export function SearchTab({
  accountName = "",
  onAdd,
  onAdded,
  onBusyChange,
}: {
  /** Logged-in AniList username; used to start from progress + 1. */
  accountName?: string;
  onAdd: (value: string) => MediaItem | null;
  onAdded: () => void;
  onBusyChange: (busy: boolean) => void;
}) {
  const { configured: sftpConfigured } = useFtpConfigured();
  const [value, setValue] = useState("");
  const [cards, setCards] = useState<AnilistSearchCard[]>([]);
  const [searching, setSearching] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [picked, setPicked] = useState<AnilistSearchCard | null>(null);
  const [count, setCount] = useState("1");
  const [startEpisode, setStartEpisode] = useState("1");
  const [includeFtp, setIncludeFtp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [shows, setShows] = useState<ShowPick[] | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set());
  const requestRef = useRef(0);
  const progressRequestRef = useRef(0);
  const mountedRef = useRef(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    onBusyChange(busy || searching);
  }, [busy, searching, onBusyChange]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      onBusyChange(false);
    };
  }, [onBusyChange]);

  useEffect(() => {
    if (!sftpConfigured) setIncludeFtp(false);
  }, [sftpConfigured]);

  const search = useCallback(async (ref: LookupRef) => {
    const seq = ++requestRef.current;
    setSearching(true);
    try {
      const res = await konkikaiApi.anilistSearch(
        ref.kind === "id" ? { id: ref.id } : { q: ref.query, page: 1 },
      );
      if (seq !== requestRef.current) return;
      if (!res.ok) {
        setMessage(failureMessage(res.error, res.rateLimitedFor));
        setCards([]);
        return;
      }
      setMessage(null);
      setCards(res.results);
    } catch {
      if (seq === requestRef.current) setMessage("AniList search failed");
    } finally {
      if (seq === requestRef.current) setSearching(false);
    }
  }, []);

  useEffect(() => {
    if (picked || shows) return;
    requestRef.current++;
    const ref = lookupRef(value);
    if (!ref) {
      setCards([]);
      setMessage(null);
      setSearching(false);
      return;
    }
    const timer = window.setTimeout(() => void search(ref), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [value, picked, shows, search]);

  const fetchEpisodes = async () => {
    if (!picked) return;
    const n = Math.max(1, Math.min(20, Number(count) || 1));
    const start = Math.max(1, Number(startEpisode) || 1);
    setBusy(true);
    try {
      const res = await konkikaiApi.anilistMediaEpisodes({
        mediaId: picked.id,
        count: n,
        startEpisode: start,
        includeFtp: sftpConfigured && includeFtp,
        title: picked.title ?? undefined,
        episodes: picked.episodes ?? undefined,
        format: picked.format ?? undefined,
        seasonYear: picked.seasonYear ?? undefined,
        coverImage: picked.coverImage ?? undefined,
      });
      if (!res.ok) {
        toast.error(res.message || res.error || "Could not find episodes");
        return;
      }
      const nextShows: ShowPick[] = (res.shows || []).map((s) => ({
        id: s.mediaId,
        title: s.title || picked.title || "Untitled",
        coverImage: s.coverImage ?? picked.coverImage,
        format: s.format ?? picked.format,
        seasonYear: s.seasonYear ?? picked.seasonYear,
        episodes: s.episodes ?? picked.episodes,
        files: s.files || [],
      }));
      if (nextShows.length === 0 || nextShows.every((s) => s.files.length === 0)) {
        toast.message("No episode files found");
        setShows([]);
        setSelectedIds(new Set());
        return;
      }
      setShows(nextShows);
      setSelectedIds(new Set(nextShows.map((s) => s.id)));
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not find episodes");
    } finally {
      setBusy(false);
    }
  };

  const confirmAdd = () => {
    if (!shows) return;
    let added = 0;
    for (const show of shows) {
      if (!selectedIds.has(show.id)) continue;
      for (const file of show.files) {
        if (file.path && onAdd(file.path)) added += 1;
      }
    }
    toast.success(`Added ${added} file${added === 1 ? "" : "s"}`);
    if (added > 0 && mountedRef.current) onAdded();
    setShows(null);
    setSelectedIds(new Set());
    setPicked(null);
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-3 pb-4">
      <p className="text-sm text-muted-foreground">
        Search AniList for one show, then add episode files from the library
        {sftpConfigured ? " (or SFTP filenames)" : ""}.
      </p>

      {!picked && !shows ? (
        <>
          <div className="relative mt-3">
            <Input
              ref={inputRef}
              type="text"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="Title, AniList URL or id"
              aria-label="AniList title, URL or id"
              className="h-9 pr-9"
            />
            {searching ? (
              <Loader2
                className="absolute top-1/2 right-3 size-4 -translate-y-1/2 animate-spin text-muted-foreground"
                aria-hidden
              />
            ) : null}
          </div>
          {message ? <p className="mt-2 text-sm text-destructive">{message}</p> : null}
          {cards.length > 0 ? (
            <div className="mt-3 grid max-h-[55dvh] grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-2">
              {cards.map((card) => (
                <AnilistMediaCard
                  key={card.id}
                  card={{
                    id: card.id,
                    title: card.title || "Untitled",
                    coverImage: card.coverImage,
                    format: card.format,
                    seasonYear: card.seasonYear,
                    episodes: card.episodes,
                    synopsis: card.synopsis,
                  }}
                  onClick={() => {
                    const seq = ++progressRequestRef.current;
                    setPicked(card);
                    setCount("1");
                    const total =
                      card.episodes != null && card.episodes > 0 ? card.episodes : null;
                    setStartEpisode("1");
                    if (!accountName) return;
                    void (async () => {
                      try {
                        const pr = await konkikaiApi.anilistMediaProgress(accountName, card.id);
                        if (seq !== progressRequestRef.current) return;
                        if (!pr.ok || typeof pr.progress !== "number") {
                          toast.message("AniList progress unavailable — set start episode manually");
                          return;
                        }
                        const progress = Math.max(0, pr.progress);
                        let start = progress + 1;
                        if (total != null) start = Math.min(start, total);
                        setStartEpisode(String(Math.max(1, start)));
                      } catch {
                        if (seq !== progressRequestRef.current) return;
                        toast.message("AniList progress unavailable — set start episode manually");
                      }
                    })();
                  }}
                />
              ))}
            </div>
          ) : null}
        </>
      ) : null}

      {picked && !shows ? (
        <div className="mt-3 space-y-3">
          <AnilistMediaCard
            card={{
              id: picked.id,
              title: picked.title || "Untitled",
              coverImage: picked.coverImage,
              format: picked.format,
              seasonYear: picked.seasonYear,
              episodes: picked.episodes,
            }}
            selected
          />
          {(() => {
            const total =
              picked.episodes != null && picked.episodes > 0 ? picked.episodes : null;
            const startMax = total ?? 9999;
            const startVal = Math.max(1, Math.min(startMax, Number(startEpisode) || 1));
            const countMax = Math.min(20, total != null ? Math.max(1, total - startVal + 1) : 20);
            return (
              <div className="grid grid-cols-2 gap-2">
                <label className="flex flex-col gap-1 text-xs">
                  <span className="text-muted-foreground">
                    Start episode{total != null ? ` (max ${total})` : ""}
                  </span>
                  <Input
                    type="number"
                    min={1}
                    max={startMax}
                    value={startEpisode}
                    onChange={(e) => {
                      const n = Number(e.target.value) || 1;
                      setStartEpisode(String(Math.max(1, Math.min(startMax, n))));
                    }}
                    className="h-9"
                    disabled={busy}
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs">
                  <span className="text-muted-foreground">
                    Episode count{total != null ? ` (max ${countMax})` : ""}
                  </span>
                  <Input
                    type="number"
                    min={1}
                    max={countMax}
                    value={count}
                    onChange={(e) => {
                      const n = Number(e.target.value) || 1;
                      setCount(String(Math.max(1, Math.min(countMax, n))));
                    }}
                    className="h-9"
                    disabled={busy}
                  />
                </label>
              </div>
            );
          })()}
          {sftpConfigured ? (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={includeFtp}
                onChange={(e) => setIncludeFtp(e.target.checked)}
                className="size-4 rounded border-border"
                disabled={busy}
              />
              Also search SFTP (add filenames only)
            </label>
          ) : null}
          <div className="flex gap-2">
            <Button
              type="button"
              variant="secondary"
              className="flex-1"
              disabled={busy}
              onClick={() => setPicked(null)}
            >
              Back
            </Button>
            <Button
              type="button"
              className="flex-1"
              disabled={busy}
              onClick={() => void fetchEpisodes()}
            >
              {busy ? "Working…" : "Next"}
            </Button>
          </div>
        </div>
      ) : null}

      {shows ? (
        <>
          {shows.length > 0 ? (
            <ShowPicker
              shows={shows}
              selectedIds={selectedIds}
              onChange={setSelectedIds}
              disabled={busy}
            />
          ) : (
            <p className="mt-3 text-sm text-muted-foreground">Nothing to add.</p>
          )}
          <div className="mt-4 flex gap-2">
            <Button
              type="button"
              variant="secondary"
              className="flex-1"
              disabled={busy}
              onClick={() => {
                setShows(null);
                setSelectedIds(new Set());
              }}
            >
              Back
            </Button>
            <Button
              type="button"
              className="flex-1"
              disabled={busy || selectedIds.size === 0}
              onClick={confirmAdd}
            >
              Add
            </Button>
          </div>
        </>
      ) : null}
    </div>
  );
}
