import { Fragment, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { ChevronsUpDown } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { languageFlag } from "@/lib/player/language-flag";
import { filterChoices, type TrackChoice } from "@/lib/player/track-choices";
import { cn } from "@/lib/utils";

export const TRACK_BUTTON_CLASS =
  "h-8 rounded-md border border-border bg-card px-3 text-sm disabled:opacity-50 aria-disabled:opacity-50";
export const TRACK_BUTTON_SELECTED_CLASS =
  "border-foreground bg-foreground font-bold text-background";

/** The flag of the choice's language, where known, and its label. */
export function TrackChoiceLabel({ choice }: { choice: TrackChoice }) {
  const flag = languageFlag(choice.lang);
  return (
    <>
      {flag && (
        <>
          <span aria-hidden>{flag}</span>{" "}
        </>
      )}
      {choice.label}
    </>
  );
}

/** A field with the current choice, which opens a filterable list of all choices. */
export function TrackPicker({
  label,
  choices,
  value,
  disabled,
  onChange,
}: {
  label: string;
  choices: readonly TrackChoice[];
  value: number | null;
  disabled?: boolean;
  onChange: (id: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const pressedByTouch = useRef(false);
  const current = choices.find((choice) => choice.id === value);
  const placeholder = `Choose (${choices.length})`;

  return (
    <Popover open={open} onOpenChange={(next) => setOpen(next && !disabled)}>
      <PopoverTrigger
        // Not `disabled`, which would lose the focus that returns here after a pick.
        aria-disabled={disabled}
        onPointerDown={(event) => {
          pressedByTouch.current = event.pointerType === "touch";
        }}
        onKeyDown={() => {
          pressedByTouch.current = false;
        }}
        aria-label={`${label}: ${current?.label ?? placeholder}`}
        className={cn(
          TRACK_BUTTON_CLASS,
          "flex min-w-0 max-w-full items-center gap-1.5",
          current && TRACK_BUTTON_SELECTED_CLASS,
        )}
      >
        <span className="min-w-0 truncate">
          {current ? <TrackChoiceLabel choice={current} /> : placeholder}
        </span>
        <ChevronsUpDown aria-hidden className="size-3.5 shrink-0" />
      </PopoverTrigger>
      <PopoverContent
        align="start"
        aria-label={label}
        // The height limit includes the filter, so that only the list below it shrinks and scrolls.
        className="flex max-h-[var(--radix-popover-content-available-height)] w-80 max-w-[calc(100vw-2rem)] flex-col p-0"
        onOpenAutoFocus={(event) => {
          // Focusing the filter would open the on-screen keyboard, which covers the list.
          if (pressedByTouch.current) event.preventDefault();
        }}
      >
        <FilterableChoices
          label={label}
          choices={choices}
          value={value}
          onPick={(id) => {
            // Setting a quality again could still disturb the playback of HLS.
            if (id !== value) onChange(id);
            setOpen(false);
          }}
        />
      </PopoverContent>
    </Popover>
  );
}

/** Mounted only while the popover is open, so each opening starts without a filter. */
function FilterableChoices({
  label,
  choices,
  value,
  onPick,
}: {
  label: string;
  choices: readonly TrackChoice[];
  value: number | null;
  onPick: (id: number) => void;
}) {
  const [query, setQuery] = useState("");
  const [highlightedId, setHighlightedId] = useState(value);
  const list = useRef<HTMLDivElement | null>(null);
  const listId = useId();
  const optionId = (id: number) => `${listId}-option-${id}`;

  const shown = filterChoices(choices, query);
  // The first one while filtering, or when an update removed the highlighted one.
  const active = Math.max(shown.findIndex((choice) => choice.id === highlightedId), 0);
  const activeChoice = shown.at(active);

  const scrollToOption = (id: number) =>
    document.getElementById(optionId(id))?.scrollIntoView({ block: "nearest" });

  // Only on mount: `tracks` events re-render the list while the user scrolls it.
  useEffect(() => {
    // Radix places the popover, and limits its height, only after this effect.
    // Until then it is off-screen and the list may be taller than it ends up.
    const frame = requestAnimationFrame(() => {
      // Keep the height while filtering: Radix picks the side again whenever the popover
      // changes its size, so a shorter list would move it from above the field to below it.
      if (list.current) {
        list.current.style.height = `${list.current.getBoundingClientRect().height}px`;
      }
      if (value !== null) scrollToOption(value);
    });
    return () => cancelAnimationFrame(frame);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the current choice at opening
  }, []);

  const filter = (next: string) => {
    setQuery(next);
    setHighlightedId(null);
    if (list.current) list.current.scrollTop = 0;
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    // Enter and the arrow keys belong to the input method while it composes text.
    if (event.nativeEvent.isComposing || !activeChoice) return;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        const next = shown[Math.min(Math.max(active + step, 0), shown.length - 1)];
        setHighlightedId(next.id);
        scrollToOption(next.id);
        return;
      }
      case "Enter":
        event.preventDefault();
        onPick(activeChoice.id);
        return;
    }
  };

  return (
    <>
      <div className="shrink-0 border-b border-border p-2">
        <Input
          value={query}
          role="combobox"
          aria-label={`Filter ${label}`}
          aria-expanded
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={activeChoice && optionId(activeChoice.id)}
          placeholder="Filter"
          autoComplete="off"
          onChange={(event) => filter(event.target.value)}
          onKeyDown={onKeyDown}
        />
      </div>
      <div
        ref={list}
        id={listId}
        role="listbox"
        aria-label={label}
        className="max-h-[50dvh] min-h-0 overflow-y-auto overscroll-contain"
      >
        {shown.length === 0 && <p className="p-3 text-sm text-muted-foreground">No matches</p>}
        {shown.map((choice, index) => {
          const isCurrent = choice.id === value;
          const startsRun = !!choice.heading && choice.heading !== shown[index - 1]?.heading;
          return (
            <Fragment key={choice.id}>
              {startsRun && (
                <div
                  role="presentation"
                  className="px-2.5 pt-2.5 pb-1 text-xs font-medium text-muted-foreground"
                >
                  {choice.heading}
                </div>
              )}
              <div
                id={optionId(choice.id)}
                role="option"
                aria-selected={isCurrent}
                title={choice.detail ?? choice.label}
                // Keeps the focus in the filter, so that the arrow keys go on working.
                onMouseDown={(event) => event.preventDefault()}
                onMouseMove={(event) => {
                  // Scrolling by keyboard moves rows below a resting pointer, which is no hover.
                  if (event.movementX || event.movementY) setHighlightedId(choice.id);
                }}
                onClick={() => onPick(choice.id)}
                className={cn(
                  "flex h-[34px] cursor-pointer items-center px-2.5 text-sm",
                  // Scrolling to the first option of a run also shows its heading.
                  startsRun && "scroll-mt-8",
                  isCurrent && "bg-current-row font-bold",
                  index === active && (isCurrent ? "ring-2 ring-inset ring-ring/70" : "bg-secondary"),
                )}
              >
                <span className="min-w-0 truncate">
                  <TrackChoiceLabel choice={choice} />
                </span>
              </div>
            </Fragment>
          );
        })}
      </div>
    </>
  );
}
