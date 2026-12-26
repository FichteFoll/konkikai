import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type HTMLAttributes,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { Check, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { parsePercentField } from "@/lib/player/percent-field";
import {
  fieldReducer,
  initialFieldState,
  needsCommit,
  type FieldAction,
  type FieldState,
  type FieldStatus,
} from "@/lib/player/setting-field-state";
import { cn } from "@/lib/utils";

/** What a field's `save` resolves to: the value the server stored, or its error. */
export type FieldSaveResult<V> = { ok: true; value: V } | { ok: false; error: string };

type RowContext = { labelId: string; stacked: boolean };

/** Lets the controls of a row label themselves with the row label and pick their width. */
const SettingRowContext = createContext<RowContext | null>(null);

/**
 * One setting: label, hint and badge on the left, the control on the right.
 * Below `sm` the control wraps under the label; `stacked` does so at every width.
 */
export function SettingRow({
  label,
  hint,
  badge,
  stacked = false,
  children,
}: {
  label: string;
  hint?: ReactNode;
  badge?: ReactNode;
  stacked?: boolean;
  children: ReactNode;
}) {
  const labelId = useId();
  return (
    <div
      className={cn(
        "grid gap-x-6 gap-y-2 py-3",
        !stacked && "sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center",
      )}
    >
      <SettingLabel labelId={labelId} label={label} hint={hint} badge={badge} />
      <SettingRowContext.Provider value={{ labelId, stacked }}>
        <div className="min-w-0">{children}</div>
      </SettingRowContext.Provider>
    </div>
  );
}

function SettingLabel({
  labelId,
  label,
  hint,
  badge,
}: {
  labelId?: string;
  label: string;
  hint?: ReactNode;
  badge?: ReactNode;
}) {
  return (
    <span className="block min-w-0">
      <span className="flex flex-wrap items-center gap-2">
        <span id={labelId} className="text-sm font-medium">
          {label}
        </span>
        {badge}
      </span>
      {hint ? <span className="mt-0.5 block text-xs text-muted-foreground">{hint}</span> : null}
    </span>
  );
}

/** A short status next to a setting's label, e.g. `Active`. */
export function SettingBadge({ className, ...rest }: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      className={cn(
        "rounded-full bg-secondary px-2 py-0.5 text-[0.6875rem] font-medium text-muted-foreground",
        className,
      )}
      {...rest}
    />
  );
}

/** A row of buttons choosing one of `options`; applies immediately. */
export function SegmentedSetting<T extends string | number>({
  label,
  hint,
  value,
  options,
  onChange,
}: {
  label: string;
  hint?: ReactNode;
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <SettingRow label={label} hint={hint}>
      <SegmentedButtons value={value} options={options} onChange={onChange} />
    </SettingRow>
  );
}

function SegmentedButtons<T extends string | number>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  const row = useContext(SettingRowContext);
  return (
    <div
      role="group"
      aria-labelledby={row?.labelId}
      className="inline-flex rounded-md bg-secondary p-0.5"
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          className={cn(
            "h-8 rounded-sm px-3 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring/70 focus-visible:outline-none",
            option.value === value
              ? "bg-primary text-primary-foreground shadow-[var(--shadow-border)]"
              : "text-muted-foreground hover:text-foreground",
          )}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

/** A dropdown choosing one of `options`; applies immediately. */
export function SelectSetting<T extends string>({
  label,
  hint,
  value,
  options,
  onChange,
}: {
  label: string;
  hint?: ReactNode;
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <SettingRow label={label} hint={hint}>
      <SelectControl value={value} options={options} onChange={onChange} />
    </SettingRow>
  );
}

function SelectControl<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  const row = useContext(SettingRowContext);
  return (
    <select
      aria-labelledby={row?.labelId}
      className="h-9 rounded-md bg-secondary px-3 text-sm text-foreground shadow-[var(--shadow-border)] outline-none focus-visible:ring-2 focus-visible:ring-ring/70"
      value={value}
      onChange={(e) => onChange(e.target.value as T)}
    >
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </select>
  );
}

/** A checkbox setting; the whole row toggles, and the change applies immediately. */
export function ToggleRow({
  label,
  hint,
  badge,
  checked,
  disabled = false,
  onChange,
}: {
  label: string;
  hint?: ReactNode;
  badge?: ReactNode;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label
      className={cn(
        "flex items-start justify-between gap-6 py-3",
        disabled ? "opacity-70" : "cursor-pointer",
      )}
    >
      <SettingLabel label={label} hint={hint} badge={badge} />
      <input
        type="checkbox"
        className="mt-0.5 size-4 shrink-0 accent-[var(--playing)]"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
    </label>
  );
}

/**
 * The save-on-blur model of one text field over `setting-field-state`.
 * `initial` is the server value, `undefined` until it has loaded;
 * a field never saves before that, and a later load keeps a draft the user already typed.
 * A field left or unmounted during a save saves its newer draft once that save succeeds.
 * A save that fails after the field unmounted is reported as a toast.
 */
function useCommitField({
  initial,
  save,
  validate,
  normalize,
}: {
  initial: string | undefined;
  save: (value: string) => Promise<FieldSaveResult<string>>;
  /** An error message for a value that must not be sent, or `null`. */
  validate?: (value: string) => string | null;
  /** Applied to the draft before it is compared and saved. */
  normalize?: (value: string) => string;
}) {
  const [state, setState] = useState<FieldState>(initialFieldState);
  // Read synchronously by `commit`, so that Enter followed by blur sends one save, not two.
  const stateRef = useRef(state);
  const mountedRef = useRef(false);
  // A follow-up save after unmount must use the latest callbacks, not the ones of its first render.
  const callbacksRef = useRef({ save, validate, normalize });
  callbacksRef.current = { save, validate, normalize };
  /** Set when the field was left while a save was running; cleared by the next edit. */
  const followUpRef = useRef(false);

  const dispatch = (action: FieldAction) => {
    stateRef.current = fieldReducer(stateRef.current, action);
    setState(stateRef.current);
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (initial === undefined) return;
    stateRef.current = fieldReducer(stateRef.current, { type: "load", value: initial });
    setState(stateRef.current);
  }, [initial]);

  useEffect(() => {
    if (state.status !== "saved") return;
    const id = window.setTimeout(() => {
      stateRef.current = fieldReducer(stateRef.current, { type: "settle" });
      setState(stateRef.current);
    }, 2000);
    return () => window.clearTimeout(id);
  }, [state.status]);

  const edit = (value: string) => {
    followUpRef.current = false;
    dispatch({ type: "edit", value });
  };

  const fail = (error: string) => {
    dispatch({ type: "commitFail", error });
    if (!mountedRef.current) toast.error(error);
  };

  const commit = async (): Promise<void> => {
    if (stateRef.current.status === "saving") {
      followUpRef.current = true;
      return;
    }
    followUpRef.current = false;
    const { save, validate, normalize } = callbacksRef.current;
    if (normalize) {
      const normalized = normalize(stateRef.current.draft);
      if (normalized !== stateRef.current.draft) dispatch({ type: "edit", value: normalized });
    }
    const { draft } = stateRef.current;
    if (!needsCommit(stateRef.current)) return;
    const invalid = validate?.(draft);
    if (invalid) {
      fail(invalid);
      return;
    }
    dispatch({ type: "commitStart" });
    const result = await save(draft).catch((e: unknown): FieldSaveResult<string> => ({
      ok: false,
      error: e instanceof Error ? e.message : "Save failed",
    }));
    if (!result.ok) {
      fail(result.error);
      return;
    }
    dispatch({ type: "commitOk", value: result.value });
    // Saves the draft typed during the save, unless the field still has focus and saves on its own.
    if (followUpRef.current || !mountedRef.current) await commit();
  };

  // A check mark would claim that the newer draft typed during the save was saved.
  const shown: FieldState =
    state.status === "saved" && state.draft !== state.saved ? { ...state, status: "idle" } : state;

  return { state: shown, edit, commit };
}

const FIELD_WIDTH = "w-full sm:w-72 lg:w-96 xl:w-[32rem]";

function useFieldLayout(className: string | undefined) {
  const row = useContext(SettingRowContext);
  return {
    labelledBy: row?.labelId,
    wrapperClassName: cn("min-w-0", row?.stacked === false ? FIELD_WIDTH : "w-full", className),
  };
}

/**
 * A single-line text setting that saves on blur and on Enter.
 * Without `label`, it is labelled by the enclosing `SettingRow`.
 */
export function CommitInput({
  label,
  ariaLabel,
  value,
  save,
  validate,
  placeholder,
  inputMode,
  password = false,
  className,
  inputClassName,
  suffix,
  errorContainer,
}: {
  label?: string;
  /** An accessible name without a visible label, e.g. for a field inside a sentence. */
  ariaLabel?: string;
  /** The server value; `undefined` while loading. */
  value: string | undefined;
  save: (value: string) => Promise<FieldSaveResult<string>>;
  validate?: (value: string) => string | null;
  placeholder?: string;
  inputMode?: HTMLAttributes<HTMLInputElement>["inputMode"];
  /** Hides the input, and saves it with its surrounding spaces. */
  password?: boolean;
  /** Classes of the wrapper around label, field, status and error, e.g. a width. */
  className?: string;
  inputClassName?: string;
  /** Shown right after the field, before the status, e.g. a unit. */
  suffix?: ReactNode;
  /**
   * Where the error is rendered instead of below the field, so that it does not reflow
   * the surrounding content; `null` until that element is mounted.
   */
  errorContainer?: HTMLElement | null;
}) {
  const { state, edit, commit } = useCommitField({
    initial: value,
    save,
    validate,
    normalize: password ? undefined : (s) => s.trim(),
  });
  const { labelledBy, wrapperClassName } = useFieldLayout(className);
  const id = useId();
  const errorId = `${id}-error`;
  const error = (
    <FieldError id={errorId} error={state.status === "error" ? state.error : undefined} />
  );

  return (
    <div className={wrapperClassName}>
      {label ? (
        <label htmlFor={id} className="mb-1 block text-xs text-muted-foreground">
          {label}
        </label>
      ) : null}
      <div className={cn("flex items-center gap-2", suffix !== undefined && "gap-0")}>
        <Input
          id={id}
          type={password ? "password" : "text"}
          aria-label={ariaLabel}
          aria-labelledby={label || ariaLabel ? undefined : labelledBy}
          aria-invalid={state.status === "error"}
          aria-describedby={errorId}
          value={state.draft}
          placeholder={placeholder}
          inputMode={inputMode}
          spellCheck={false}
          autoCapitalize="off"
          autoComplete={password ? "new-password" : "off"}
          className={cn("h-9 min-w-0 font-mono", inputClassName)}
          onChange={(e) => edit(e.target.value)}
          onBlur={() => void commit()}
          onKeyDown={(e) => {
            if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
            e.preventDefault();
            void commit();
          }}
        />
        {suffix}
        <FieldStatusIcon
          status={state.status}
          className={suffix !== undefined ? "ml-2" : undefined}
        />
      </div>
      {errorContainer === undefined
        ? error
        : errorContainer
          ? createPortal(error, errorContainer)
          : null}
    </div>
  );
}

function splitLines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/**
 * A list setting edited one value per line, saved on blur.
 * Empty lines are dropped; after saving, the field shows the list `save` resolves to.
 * Without a label of its own, it is labelled by the enclosing `SettingRow`.
 */
export function CommitTextarea({
  value,
  save,
  placeholder,
  rows = 4,
  className,
  error,
}: {
  /** The server list; `undefined` while loading. */
  value: string[] | undefined;
  save: (values: string[]) => Promise<FieldSaveResult<string[]>>;
  placeholder?: string;
  rows?: number;
  className?: string;
  /** A problem with the server list itself, shown until a save reports its own. */
  error?: string;
}) {
  const { state, edit, commit } = useCommitField({
    initial: value?.join("\n"),
    normalize: (text) => splitLines(text).join("\n"),
    save: async (text) => {
      const result = await save(splitLines(text));
      return result.ok ? { ok: true, value: result.value.join("\n") } : result;
    },
  });
  const { labelledBy, wrapperClassName } = useFieldLayout(className);
  const errorId = useId();
  const shownError = state.status === "error" ? state.error : error;

  return (
    <div className={wrapperClassName}>
      <div className="flex items-start gap-2">
        <textarea
          aria-labelledby={labelledBy}
          aria-invalid={shownError !== undefined}
          aria-describedby={errorId}
          className="min-w-0 flex-1 resize-y rounded-md bg-secondary px-3 py-2 font-mono text-xs text-foreground shadow-[var(--shadow-border)] outline-none placeholder:text-fg-subtle focus-visible:ring-2 focus-visible:ring-ring/70"
          rows={rows}
          value={state.draft}
          placeholder={placeholder}
          spellCheck={false}
          onChange={(e) => edit(e.target.value)}
          onBlur={() => void commit()}
        />
        <FieldStatusIcon status={state.status} className="mt-2" />
      </div>
      <FieldError id={errorId} error={shownError} />
    </div>
  );
}

function FieldStatusIcon({ status, className }: { status: FieldStatus; className?: string }) {
  return (
    <span aria-live="polite" className={cn("flex size-4 shrink-0", className)}>
      {status === "saving" ? (
        <>
          <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />
          <span className="sr-only">Saving</span>
        </>
      ) : status === "saved" ? (
        <>
          <Check className="size-4 text-playing" aria-hidden />
          <span className="sr-only">Saved</span>
        </>
      ) : null}
    </span>
  );
}

function FieldError({ id, error }: { id: string; error: string | undefined }) {
  return (
    <p id={id} aria-live="polite" className="mt-1 text-xs text-destructive empty:hidden">
      {error}
    </p>
  );
}

function validatePercent(raw: string): string | null {
  const parsed = parsePercentField(raw);
  return parsed.ok ? null : parsed.error;
}

/** A number field inside the progress rule sentence; empty means the server default. */
export function PercentInput({
  label,
  placeholder,
  value,
  save,
  errorContainer,
}: {
  label: string;
  placeholder: string;
  value: string | undefined;
  save: (value: string) => Promise<FieldSaveResult<string>>;
  errorContainer: HTMLElement | null;
}) {
  return (
    <CommitInput
      ariaLabel={label}
      value={value}
      inputMode="numeric"
      placeholder={placeholder}
      validate={validatePercent}
      save={save}
      className="w-auto"
      inputClassName="w-14 text-center"
      suffix={<span className="pl-0.5 text-sm">%</span>}
      errorContainer={errorContainer}
    />
  );
}
