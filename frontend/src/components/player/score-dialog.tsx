import { createPortal } from "react-dom";
import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { Frown, Loader2, Meh, Smile, Star, type LucideIcon } from "lucide-react";
import { toast } from "sonner";
import {
  formatScore,
  isLoginError,
  normalizeScoreFormat,
  parseScoreInput,
  scoreControl,
  scoreDecimals,
  scoreErrorMessage,
  stepBelow,
  type ScoreFormat,
} from "@/lib/player/anilist-score";
import { konkikaiApi } from "@/lib/player/api";
import {
  closeScoreDialog,
  useScoreDialogRequest,
  type ScoreDialogRequest,
} from "@/lib/player/score-dialog-request";
import { useEscapeKey } from "@/lib/use-escape-key";
import { cn } from "@/lib/utils";

type Loaded = { format: ScoreFormat; score: number };

type Load =
  | { state: "loading" }
  | { state: "failed"; loginNeeded: boolean }
  | { state: "ready"; loaded: Loaded };

const SMILEY_ICONS: LucideIcon[] = [Frown, Meh, Smile];

const HALF_STEPS = Array.from({ length: 20 }, (_, i) => (i + 1) / 2);

/**
 * Asks for the AniList score of a show, with a control matching the account's
 * score format. Stays mounted; the content, and with it its Escape handler,
 * exists only while a request is open.
 */
export function ScoreDialog() {
  const request = useScoreDialogRequest((s) => s.request);
  if (!request) return null;
  return <ScoreDialogContent key={request.mediaId} request={request} />;
}

function ScoreDialogContent({ request }: { request: ScoreDialogRequest }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [loadCount, setLoadCount] = useState(0);
  const [saving, setSaving] = useState(false);
  // A save's reply only acts while the dialog is still open for its show
  const isCurrent = () =>
    useScoreDialogRequest.getState().request?.mediaId === request.mediaId;
  const dismiss = () => {
    if (!saving) closeScoreDialog();
  };
  useEscapeKey(dismiss);

  useEffect(() => {
    let cancelled = false;
    konkikaiApi.anilistScoreGet(request.mediaId).then(
      (res) => {
        if (cancelled) return;
        if (!res.ok) {
          setLoad({ state: "failed", loginNeeded: isLoginError(res.error) });
          return;
        }
        const format = normalizeScoreFormat(res.scoreFormat);
        setLoad({ state: "ready", loaded: { format, score: res.score } });
      },
      () => {
        if (!cancelled) setLoad({ state: "failed", loginNeeded: false });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [request.mediaId, loadCount]);

  const reload = () => {
    setLoad({ state: "loading" });
    setLoadCount((n) => n + 1);
  };

  const save = async (format: ScoreFormat, value: number) => {
    setSaving(true);
    let res: Awaited<ReturnType<typeof konkikaiApi.anilistScore>>;
    try {
      res = await konkikaiApi.anilistScore(request.mediaId, value, format);
    } catch {
      toast.error("Could not save score");
      return;
    } finally {
      setSaving(false);
    }
    if (res.ok) {
      toast.success(value === 0 ? "Score removed" : `Scored ${formatScore(res.score, format)}`);
      if (isCurrent()) closeScoreDialog();
      return;
    }
    if (res.error === "score_format_changed") {
      toast.error("Your AniList score format changed, pick the score again");
      if (isCurrent()) reload();
      return;
    }
    toast.error(scoreErrorMessage(res.error));
  };

  return createPortal(
    <div
      data-overlay
      className="fixed inset-0 z-[70] flex items-end justify-center sm:items-center"
    >
      <button
        type="button"
        className="absolute inset-0 bg-black/50"
        aria-label="Close"
        disabled={saving}
        onClick={dismiss}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="score-dialog-title"
        className="relative z-10 w-full max-w-lg rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl sm:rounded-2xl sm:pb-4"
      >
        <h2 id="score-dialog-title" className="text-lg font-semibold tracking-tight">
          Score {request.title}
        </h2>
        {load.state === "ready" ? (
          <ScorePicker
            loaded={load.loaded}
            busy={saving}
            onSave={(value) => void save(load.loaded.format, value)}
            onCancel={dismiss}
          />
        ) : (
          <>
            {load.state === "loading" ? (
              <p className="mt-3 flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 animate-spin" aria-hidden />
                Loading score
              </p>
            ) : (
              <p className="mt-3 text-sm text-destructive">
                {load.loginNeeded
                  ? "Log in to AniList again to score this show"
                  : "Could not load the score from AniList"}
              </p>
            )}
            <div className="mt-4 flex justify-end gap-2">
              <CancelButton onClick={dismiss} />
              {load.state === "failed" && !load.loginNeeded ? (
                <button
                  type="button"
                  className="rounded-lg bg-foreground px-3 py-2 text-sm font-medium text-background"
                  onClick={reload}
                >
                  Retry
                </button>
              ) : null}
            </div>
          </>
        )}
      </div>
    </div>,
    document.body,
  );
}

function CancelButton({ disabled = false, onClick }: { disabled?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      disabled={disabled}
      className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary disabled:opacity-50"
      onClick={onClick}
    >
      Cancel
    </button>
  );
}

function ScorePicker({
  loaded,
  busy,
  onSave,
  onCancel,
}: {
  loaded: Loaded;
  busy: boolean;
  onSave: (value: number) => void;
  onCancel: () => void;
}) {
  const { format } = loaded;
  const control = scoreControl(format);
  const decimals = scoreDecimals(format);
  const initial = loaded.score > 0 ? loaded.score : null;
  const [value, setValue] = useState<number | null>(initial);
  const [text, setText] = useState(initial === null ? "" : initial.toFixed(decimals));
  // The slider keeps the last valid value while the text is being edited into another one
  const [sliderValue, setSliderValue] = useState(initial ?? 0);
  const [error, setError] = useState<string | null>(null);
  /** The button below a score between two buttons, such as 7 for 7.3. */
  const betweenFrom = value === null || HALF_STEPS.includes(value) ? null : stepBelow(value);
  const canSave = !busy && value !== null && value !== loaded.score;

  const select = (next: number) => {
    setValue(next);
    setSliderValue(next);
    setText(next.toFixed(decimals));
    setError(null);
  };

  const clear = () => {
    setValue(null);
    setSliderValue(0);
    setText("");
    setError(null);
  };

  const type = (raw: string) => {
    setText(raw);
    const parsed = parseScoreInput(raw, format);
    setValue(parsed.ok ? parsed.value : null);
    if (parsed.ok) setSliderValue(parsed.value);
    setError(parsed.ok || !raw.trim() ? null : parsed.error);
  };

  const scoreButton = (n: number, className?: string, style?: CSSProperties) => (
    <ScoreButton
      key={n}
      label={`Score ${n} of ${control.max}`}
      pressed={value === n}
      className={className}
      style={style}
      onClick={() => select(n)}
    >
      {n}
    </ScoreButton>
  );

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSave) onSave(value);
      }}
    >
      <div className="mt-4">
        {control.kind === "smileys" ? (
          <div className="flex justify-center gap-4">
            {SMILEY_ICONS.map((Icon, i) => (
              <button
                key={i}
                type="button"
                aria-label={`Score ${i + 1} of ${control.max}`}
                aria-pressed={value === i + 1}
                className={cn(
                  "rounded-full p-2 transition-colors",
                  value === i + 1
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-secondary",
                )}
                onClick={() => select(i + 1)}
              >
                <Icon className="size-10" aria-hidden />
              </button>
            ))}
          </div>
        ) : null}
        {control.kind === "stars" ? (
          <div className="flex justify-center gap-1">
            {Array.from({ length: control.max }, (_, i) => i + 1).map((n) => (
              <button
                key={n}
                type="button"
                aria-label={`Score ${n} of ${control.max}`}
                aria-pressed={value === n}
                className="rounded-md p-1.5 text-amber-400 hover:bg-secondary"
                onClick={() => select(n)}
              >
                <Star
                  className={cn("size-9", value !== null && n <= value && "fill-current")}
                  aria-hidden
                />
              </button>
            ))}
          </div>
        ) : null}
        {control.kind === "buttons" ? (
          <div className="grid grid-cols-10 gap-1">
            {Array.from({ length: control.max }, (_, i) => scoreButton(i + 1))}
          </div>
        ) : null}
        {control.kind === "half-buttons" ? (
          // Every button spans two of 21 columns and starts at twice its value,
          // so each half step sits between its whole neighbours one row above;
          // the row between them marks a score that lies between two buttons
          <div className="grid grid-cols-21 gap-1">
            {HALF_STEPS.map((n) =>
              scoreButton(n, Number.isInteger(n) ? undefined : "text-xs", {
                gridColumn: `${n * 2} / span 2`,
                gridRow: Number.isInteger(n) ? 1 : 3,
              }),
            )}
            {/* From the middle of the button below the score to the middle of the one above it. */}
            <span
              data-between={betweenFrom ?? undefined}
              className={cn("h-1 rounded-full", betweenFrom !== null && "bg-primary")}
              style={{ gridColumn: `${(betweenFrom ?? 0) * 2 + 1} / span 1`, gridRow: 2 }}
              aria-hidden
            />
          </div>
        ) : null}
        {control.kind === "slider" ? (
          <input
            type="range"
            min={0}
            max={control.max}
            step={control.step}
            value={sliderValue}
            aria-label="Score"
            className="w-full accent-primary"
            onChange={(e) => {
              const next = Number(e.target.value);
              if (next === 0) clear();
              else select(next);
            }}
          />
        ) : null}
        {control.kind === "half-buttons" || control.kind === "slider" ? (
          <input
            value={text}
            onChange={(e) => type(e.target.value)}
            inputMode={control.decimals > 0 ? "decimal" : "numeric"}
            placeholder={`1-${control.max}`}
            aria-label="Score"
            aria-invalid={error !== null}
            className="mt-3 w-full rounded-xl border border-border bg-secondary/40 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-playing/40"
          />
        ) : null}
        {error ? <p className="mt-1 text-xs text-destructive">{error}</p> : null}
      </div>
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        <CancelButton disabled={busy} onClick={onCancel} />
        {loaded.score > 0 ? (
          <button
            type="button"
            disabled={busy}
            className="rounded-lg bg-secondary px-3 py-2 text-sm font-medium hover:bg-secondary/80 disabled:opacity-50"
            onClick={() => onSave(0)}
          >
            Remove score
          </button>
        ) : null}
        <button
          type="submit"
          disabled={!canSave}
          className="rounded-lg bg-foreground px-3 py-2 text-sm font-medium text-background disabled:opacity-50"
        >
          Save
        </button>
      </div>
    </form>
  );
}

function ScoreButton({
  label,
  pressed,
  className,
  style,
  onClick,
  children,
}: {
  label: string;
  pressed: boolean;
  className?: string;
  style?: CSSProperties;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={pressed}
      style={style}
      className={cn(
        "h-10 rounded-md text-sm font-medium tabular-nums transition-colors",
        pressed ? "bg-primary text-primary-foreground" : "bg-secondary hover:bg-secondary/80",
        className,
      )}
      onClick={onClick}
    >
      {children}
    </button>
  );
}
