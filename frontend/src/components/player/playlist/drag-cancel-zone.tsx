import type { Ref } from "react";
import { X } from "lucide-react";

/**
 * Drop target that cancels a playlist drag: shown, placed and highlighted
 * via the DOM by `usePlaylistDrag`, which hit-tests it against the pointer.
 */
export function DragCancelZone({ ref }: { ref: Ref<HTMLDivElement> }) {
  return (
    <div
      ref={ref}
      className="pointer-events-none fixed z-[99] hidden -translate-x-1/2 items-center gap-2 rounded-full border-2 border-dashed border-border bg-background px-5 py-3 text-sm font-medium text-muted-foreground shadow-lg data-[over]:border-destructive data-[over]:text-destructive"
      aria-hidden
    >
      <X className="size-4" />
      Drop here to cancel
    </div>
  );
}
