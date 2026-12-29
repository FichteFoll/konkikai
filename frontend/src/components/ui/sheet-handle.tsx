import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

/**
 * Bar at the top of a sheet that drags it down (see `useDragToClose`) or closes it with a click.
 * It takes the full width, so that it is easy to hit.
 */
export function SheetHandle({ className, ...rest }: ComponentProps<"button">) {
  return (
    <button
      type="button"
      data-sheet-handle
      className={cn(
        "group flex h-8 shrink-0 cursor-grab touch-none items-center justify-center select-none focus-visible:outline-none active:cursor-grabbing",
        className,
      )}
      {...rest}
    >
      <span className="h-1 w-10 rounded-full bg-muted-foreground/40 transition-colors group-hover:bg-muted-foreground group-focus-visible:ring-2 group-focus-visible:ring-ring/70" />
    </button>
  );
}
