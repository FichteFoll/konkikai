import { createPortal } from "react-dom";
import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { toast } from "sonner";
import { konkikaiApi, type AnilistSearchCard } from "@/lib/player/api";
import { anilistFormatLabel, parseAnilistRef, type AnilistRef } from "@/lib/player/anilist-ref";
import { useEscapeKey } from "@/lib/use-escape-key";
import { cn } from "@/lib/utils";

const SEARCH_DEBOUNCE_MS = 600;
const MIN_QUERY_LENGTH = 3;

type LookupRef = Exclude<AnilistRef, { kind: "empty" }>;

type MappingInfo = Awaited<ReturnType<typeof konkikaiApi.anilistMapping>>;

type Results = {
  ref: LookupRef;
  page: number;
  hasNextPage: boolean;
  cards: AnilistSearchCard[];
};

function lookupRef(input: string): LookupRef | null {
  const ref = parseAnilistRef(input);
  if (ref.kind === "empty") return null;
  if (ref.kind === "search" && ref.query.length < MIN_QUERY_LENGTH) return null;
  return ref;
}

function sameRef(a: LookupRef, b: LookupRef): boolean {
  if (a.kind === "id") return b.kind === "id" && a.id === b.id;
  return b.kind === "search" && a.query === b.query;
}

function failureMessage(error: string | undefined, rateLimitedFor: number | undefined): string {
  if (error !== "rate_limited") return "AniList is unreachable";
  const seconds = Math.max(1, Math.ceil(rateLimitedFor ?? 0));
  return `AniList is rate limiting requests, try again in ${seconds} s`;
}

function currentMatchLabel(current: MappingInfo["current"]): string {
  if (current.matched) return current.title || "Untitled";
  if (current.mode === "unmatched") return "Unmatched (not AniList)";
  if (current.rateLimited) return "Not known yet, AniList is rate limiting requests";
  return "No match";
}

/**
 * The series title in a series key, which carries a ` S<n>` suffix for seasons 2 and up
 * and a ` (<year>)` suffix for a year after the parsed title.
 */
function seriesTitleOfKey(key: string): string {
  return key.replace(/ S\d+$/, "").replace(/ \(\d{4}\)$/, "");
}

/**
 * Whether the parser reads `title` as the series title of `key`, regardless of case.
 * A title may end in a year itself, such as `Pocket Monsters (2023)`,
 * so the key also matches with its year suffix kept.
 */
function keyHasTitle(key: string, title: string): boolean {
  const wanted = title.toLowerCase();
  const withYear = key.replace(/ S\d+$/, "");
  return withYear.toLowerCase() === wanted || seriesTitleOfKey(key).toLowerCase() === wanted;
}

/** What a match chosen in the dialog applies to. */
function mappingScope({ key, link }: MappingInfo): string {
  if (!link) return `All episodes of ${key}`;
  if (link.channel === null) return "This video only";
  return `All episodes of ${key} from ${link.channel}`;
}

function cardMeta(card: AnilistSearchCard): string {
  return [
    anilistFormatLabel(card.format),
    card.seasonYear ?? "",
    card.episodes != null ? `${card.episodes} eps` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function AnilistMappingDialog({ source, onClose }: { source: string; onClose: () => void }) {
  const [info, setInfo] = useState<MappingInfo | null>(null);
  const current = info?.current;
  const isLink = info?.link != null;
  const [loadFailed, setLoadFailed] = useState(false);
  const [value, setValue] = useState("");
  const [results, setResults] = useState<Results | null>(null);
  const [searching, setSearching] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  /** The draft of the "Correct series title" form, or `null` while the form is closed. */
  const [titleDraft, setTitleDraft] = useState<string | null>(null);
  const [addingTitle, setAddingTitle] = useState(false);
  /** The series key after a correction whose title the parser still does not read. */
  const [stillParsedAs, setStillParsedAs] = useState<string | null>(null);
  /** Bumped per request and on every input change; older responses are dropped. */
  const requestRef = useRef(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);
  const correcting = titleDraft !== null;
  useEscapeKey(onClose);
  // Registered after the dialog's handler, so Escape closes the form first.
  useEscapeKey(() => setTitleDraft(null), correcting);

  useEffect(() => {
    let cancelled = false;
    konkikaiApi
      .anilistMapping(source)
      .then((res) => {
        if (cancelled) return;
        setInfo(res);
        setValue(res.key);
      })
      .catch(() => {
        if (!cancelled) setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [source]);

  useEffect(() => {
    if (!info) return;
    inputRef.current?.focus();
    inputRef.current?.select();
  }, [info]);

  useEffect(() => {
    if (!correcting) return;
    titleInputRef.current?.focus();
    titleInputRef.current?.select();
  }, [correcting]);

  const search = useCallback(async (ref: LookupRef, page: number) => {
    const seq = ++requestRef.current;
    setSearching(true);
    try {
      const res = await konkikaiApi.anilistSearch(
        ref.kind === "id" ? { id: ref.id } : { q: ref.query, page },
      );
      if (seq !== requestRef.current) return;
      if (!res.ok) {
        setMessage(failureMessage(res.error, res.rateLimitedFor));
        if (page === 1) setResults(null);
        return;
      }
      setMessage(null);
      const next = { ref, page, hasNextPage: Boolean(res.hasNextPage) };
      setResults((prev) => {
        if (page === 1 || !prev || !sameRef(prev.ref, ref)) return { ...next, cards: res.results };
        const seen = new Set(prev.cards.map((card) => card.id));
        return { ...next, cards: [...prev.cards, ...res.results.filter((c) => !seen.has(c.id))] };
      });
    } catch {
      if (seq === requestRef.current) setMessage("AniList search failed");
    } finally {
      if (seq === requestRef.current) setSearching(false);
    }
  }, []);

  useEffect(() => {
    if (!info) return;
    requestRef.current++;
    const ref = lookupRef(value);
    if (!ref) {
      setResults(null);
      setMessage(null);
      setSearching(false);
      return;
    }
    const timer = window.setTimeout(() => void search(ref, 1), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [info, value, search]);

  const applyCard = async (card: AnilistSearchCard) => {
    if (saving) return;
    setSaving(true);
    try {
      const res = await konkikaiApi.anilistSetMapping(source, card.id);
      if (res.ok) {
        toast(`Mapped to ${res.mapping?.title || card.title || `#${card.id}`}`);
        onClose();
        return;
      }
      if (res.error === "rate_limited" || res.error === "unavailable") {
        setMessage(failureMessage(res.error, res.rateLimitedFor));
      } else if (res.error === "unknown_media") {
        toast.error(`AniList has no anime #${card.id}`);
      } else {
        toast.error("Could not save the mapping");
      }
    } catch {
      toast.error("Could not save the mapping");
    } finally {
      setSaving(false);
    }
  };

  const resetToAutomatic = async () => {
    if (saving) return;
    setSaving(true);
    try {
      const res = await konkikaiApi.anilistClearMapping(source);
      if (!res.ok) {
        toast.error("Could not reset the mapping");
        return;
      }
      toast(isLink ? "Removed the match" : "Reset to the automatic match");
      onClose();
    } catch {
      toast.error("Could not reset the mapping");
    } finally {
      setSaving(false);
    }
  };

  const unmatch = async () => {
    if (saving) return;
    setSaving(true);
    try {
      const res = await konkikaiApi.anilistUnmatch(source);
      if (!res.ok) {
        toast.error("Could not clear the AniList match");
        return;
      }
      toast("Marked as unmatched");
      onClose();
    } catch {
      toast.error("Could not clear the AniList match");
    } finally {
      setSaving(false);
    }
  };

  const openCorrection = () => {
    if (!info) return;
    setStillParsedAs(null);
    setTitleDraft(seriesTitleOfKey(info.key));
  };

  const addSeriesTitle = async () => {
    const title = titleDraft?.trim();
    if (!title || addingTitle) return;
    setAddingTitle(true);
    try {
      const res = await konkikaiApi.addSeriesTitle(title);
      if (!res.ok) {
        toast.error(res.error);
        return;
      }
      // The title can change the series key, so the mapping is read again under the new key.
      const next = await konkikaiApi.anilistMapping(source).catch(() => null);
      setTitleDraft(null);
      toast(
        res.added
          ? `Added "${title}" to the series titles`
          : `"${title}" is already a series title`,
      );
      if (!next) {
        toast.error("Could not load the current match");
        return;
      }
      setInfo(next);
      setValue(next.key);
      setStillParsedAs(keyHasTitle(next.key, title) ? null : next.key);
    } finally {
      setAddingTitle(false);
    }
  };

  const scope = info ? mappingScope(info) : undefined;
  const isManual = current?.mode === "manual";
  const isUnmatched = current?.mode === "unmatched";
  const busy = (!info && !loadFailed) || searching;

  // z-[70]: above the settings sheet (z-60) and the playlist sheet (z-55)
  return createPortal(
    <div
      data-overlay
      className="fixed inset-0 z-[70] flex items-end justify-center sm:items-center"
    >
      <button
        type="button"
        className="absolute inset-0 bg-black/50"
        aria-label="Close"
        onClick={onClose}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="anilist-mapping-title"
        className="relative z-10 w-full max-w-3xl rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl sm:rounded-2xl sm:pb-4"
      >
        <h2 id="anilist-mapping-title" className="text-lg font-semibold tracking-tight">
          Fix AniList match
        </h2>
        {info && correcting ? (
          <form
            className="mt-1 flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void addSeriesTitle();
            }}
          >
            <input
              ref={titleInputRef}
              type="text"
              value={titleDraft}
              onChange={(e) => setTitleDraft(e.target.value)}
              disabled={addingTitle}
              aria-label="Series title"
              className="min-w-0 flex-1 rounded-lg border border-border bg-secondary/40 px-2 py-1 text-xs outline-none focus:ring-2 focus:ring-playing/40 disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={addingTitle || !titleDraft.trim()}
              className="shrink-0 rounded-lg px-2 py-1 text-xs hover:bg-secondary disabled:opacity-60"
            >
              Add
            </button>
            <button
              type="button"
              disabled={addingTitle}
              className="shrink-0 rounded-lg px-2 py-1 text-xs text-muted-foreground hover:bg-secondary disabled:opacity-60"
              onClick={() => setTitleDraft(null)}
            >
              Cancel
            </button>
          </form>
        ) : (
          <div className="mt-1 flex min-w-0 items-baseline gap-2">
            <p className="min-w-0 truncate text-xs text-muted-foreground" title={scope}>
              {info ? scope : loadFailed ? "" : "Loading…"}
            </p>
            {info ? (
              <button
                type="button"
                className="shrink-0 text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
                onClick={openCorrection}
              >
                Correct series title
              </button>
            ) : null}
          </div>
        )}
        {stillParsedAs ? (
          <p className="mt-1 text-xs text-destructive">
            The parser still reads this {isLink ? "link" : "file"} as {stillParsedAs}.
          </p>
        ) : null}
        {current ? (
          <p className="mt-2 flex min-w-0 items-baseline gap-1.5 text-sm">
            <span className="shrink-0 text-muted-foreground">Current:</span>
            <span className="min-w-0 truncate">{currentMatchLabel(current)}</span>
            {current.matched && current.id != null ? (
              <span className="shrink-0 font-mono text-xs text-muted-foreground">
                #{current.id}
              </span>
            ) : null}
            {isManual ? (
              <span className="shrink-0 rounded bg-playing/15 px-1.5 text-xs text-playing">
                manual
              </span>
            ) : null}
          </p>
        ) : null}
        {loadFailed ? (
          <p className="mt-2 text-sm text-destructive">Could not load the current match</p>
        ) : null}

        <div className="relative mt-3">
          <input
            ref={inputRef}
            type="text"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            disabled={!info}
            placeholder="Title, AniList URL or id"
            aria-label="AniList title, URL or id"
            className="w-full rounded-xl border border-border bg-secondary/40 px-3 py-2 pr-9 text-sm outline-none focus:ring-2 focus:ring-playing/40 disabled:opacity-60"
          />
          {busy ? (
            <Loader2
              className="absolute top-1/2 right-3 size-4 -translate-y-1/2 animate-spin text-muted-foreground"
              aria-hidden
            />
          ) : null}
        </div>
        {message ? <p className="mt-2 text-sm text-destructive">{message}</p> : null}

        {results ? (
          <div className="mt-3 max-h-[55dvh] overflow-y-auto">
            {results.cards.length === 0 ? (
              <p className="py-4 text-center text-sm text-muted-foreground">No results</p>
            ) : (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {results.cards.map((card) => (
                  <button
                    key={card.id}
                    type="button"
                    disabled={saving}
                    onClick={() => void applyCard(card)}
                    className={cn(
                      "flex gap-3 rounded-xl border border-border bg-secondary/30 p-2 text-left transition-colors hover:bg-secondary disabled:opacity-60",
                      card.id === current?.id && "border-playing ring-2 ring-playing/40",
                    )}
                  >
                    {card.coverImage ? (
                      <img
                        src={card.coverImage}
                        alt=""
                        loading="lazy"
                        referrerPolicy="no-referrer"
                        className="aspect-[2/3] w-16 shrink-0 rounded-md bg-muted object-cover"
                      />
                    ) : (
                      <div className="aspect-[2/3] w-16 shrink-0 rounded-md bg-muted" aria-hidden />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="line-clamp-2 text-sm font-medium">
                        {card.title || `#${card.id}`}
                      </div>
                      <div className="mt-0.5 text-xs text-muted-foreground">{cardMeta(card)}</div>
                      {card.synopsis ? (
                        <p className="mt-1 line-clamp-3 text-xs text-muted-foreground/90">
                          {card.synopsis}
                        </p>
                      ) : null}
                    </div>
                  </button>
                ))}
              </div>
            )}
            {results.hasNextPage ? (
              <div className="mt-2 flex justify-center">
                <button
                  type="button"
                  disabled={searching}
                  className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary disabled:opacity-60"
                  onClick={() => void search(results.ref, results.page + 1)}
                >
                  {searching ? "Loading…" : "Load more"}
                </button>
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
          {info?.mapping != null ? (
            <button
              type="button"
              disabled={saving}
              className="mr-auto rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary disabled:opacity-60"
              onClick={() => void resetToAutomatic()}
            >
              {/* Links are never matched automatically. */}
              {isLink ? "Remove match" : "Reset to automatic"}
            </button>
          ) : null}
          {/* For a link, "Remove match" already does what this would. */}
          {!isUnmatched && !isLink ? (
            <button
              type="button"
              disabled={saving || !info}
              className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary disabled:opacity-60"
              onClick={() => void unmatch()}
            >
              Unmatch
            </button>
          ) : null}
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary"
            onClick={onClose}
          >
            Close
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
