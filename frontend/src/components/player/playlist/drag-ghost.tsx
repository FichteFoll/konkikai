import type { Ref } from "react";
import { GripVertical } from "lucide-react";

/** Drag ghost: filled and positioned via the DOM by `usePlaylistDrag`, no React re-renders on move. */
export function DragGhost({ ref }: { ref: Ref<HTMLDivElement> }) {
  return (
    <div
      ref={ref}
      className="pointer-events-none fixed top-0 left-0 z-[100] hidden max-w-sm items-start gap-2 rounded-xl border border-border bg-background px-3 py-2.5 shadow-lg will-change-transform"
      style={{ transform: "translate3d(-9999px,-9999px,0)" }}
      aria-hidden
    >
      <GripVertical className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <div data-overlay-single className="flex min-w-0 items-baseline gap-1.5">
          <span data-overlay-title className="min-w-0 truncate text-sm font-medium" />
          <span
            data-overlay-ep
            className="shrink-0 font-mono text-xs font-semibold text-muted-foreground"
          />
        </div>
        <div
          data-overlay-rows
          className="hidden max-h-[40vh] min-w-0 flex-col gap-0.5 overflow-hidden"
        />
      </div>
    </div>
  );
}
