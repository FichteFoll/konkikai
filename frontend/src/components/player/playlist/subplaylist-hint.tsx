import { useCallback, useEffect, useRef, useState } from "react";
import { Layers } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { membershipLabel, type SubplaylistMembership } from "@/lib/player/subplaylists";
import { cn } from "@/lib/utils";

const HOVER_DELAY_MS = 300;

/**
 * Icon of a main playlist row whose entry is also in sub-playlists.
 * Their names show on hover, and on tap, since touch screens have no tooltips.
 */
export function SubplaylistHint({
  memberships,
  interactive,
}: {
  memberships: readonly SubplaylistMembership[];
  /** Off while selecting, so that a tap on the icon toggles the row. */
  interactive: boolean;
}) {
  const [open, setOpen] = useState(false);
  const hoverTimer = useRef<number | undefined>(undefined);
  const lastPointerType = useRef("");
  const iconRef = useRef<HTMLButtonElement>(null);

  const close = useCallback(() => {
    window.clearTimeout(hoverTimer.current);
    setOpen(false);
  }, []);

  useEffect(() => () => window.clearTimeout(hoverTimer.current), []);

  useEffect(() => {
    if (!open) return;
    const onScroll = (event: Event) => {
      // Other areas scroll on their own, for example the log when a line arrives.
      if ((event.target as Node).contains(iconRef.current)) close();
    };
    // Capturing, since the playlist scrolls in an element of its own in some layouts.
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    return () => window.removeEventListener("scroll", onScroll, { capture: true });
  }, [open, close]);

  return (
    <Popover open={open && interactive} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          ref={iconRef}
          type="button"
          className={cn(
            // The pseudo-element enlarges the tap area beyond the icon.
            "relative inline-flex h-4 w-5 shrink-0 items-center justify-center rounded-sm text-muted-foreground before:absolute before:-inset-x-1.5 before:-inset-y-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/70",
            memberships.every((m) => m.played) && "opacity-50",
            !interactive && "pointer-events-none",
          )}
          tabIndex={interactive ? undefined : -1}
          aria-label={`Also in ${memberships.map(membershipLabel).join(", ")}`}
          // Keeps the browser from showing the tooltip of a wrapped title as well.
          title=""
          onPointerEnter={(e) => {
            if (e.pointerType !== "mouse") return;
            hoverTimer.current = window.setTimeout(() => setOpen(true), HOVER_DELAY_MS);
          }}
          onPointerLeave={(e) => {
            if (e.pointerType === "mouse") close();
          }}
          onPointerDown={(e) => {
            lastPointerType.current = e.pointerType;
          }}
          onClick={(e) => {
            if (e.detail === 0 || lastPointerType.current !== "mouse") return;
            // Hovering has opened it already, so the click must not toggle it closed.
            e.preventDefault();
            setOpen(true);
          }}
          onContextMenu={close}
        >
          <Layers className="size-3.5" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent
        side="top"
        align="center"
        collisionPadding={8}
        // Without pointer events, as React would pass them on to the row's gestures.
        className="pointer-events-none max-w-64 rounded-lg px-3 py-2"
        onOpenAutoFocus={(e) => e.preventDefault()}
        onCloseAutoFocus={(e) => e.preventDefault()}
      >
        <ul className="flex flex-col gap-0.5 text-sm">
          {memberships.map((m) => (
            <li key={m.id} className={cn("wrap-anywhere", m.played && "text-muted-foreground")}>
              {membershipLabel(m)}
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}
