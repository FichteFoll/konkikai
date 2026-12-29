import { createPortal } from "react-dom";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type HTMLAttributes,
  type ReactNode,
} from "react";
import { SheetHandle } from "@/components/ui/sheet-handle";
import { useBodyScrollLock } from "@/lib/use-body-scroll-lock";
import { useDragToClose } from "@/lib/use-drag-to-close";
import { useEscapeKey } from "@/lib/use-escape-key";
import { cn } from "@/lib/utils";

/** Matches the sheet's `duration-200` transition. */
const SLIDE_MS = 200;

type SheetCtx = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  titleId: string;
  descriptionId: string;
};

const SheetContext = createContext<SheetCtx | null>(null);

function useSheet() {
  const ctx = useContext(SheetContext);
  if (!ctx) throw new Error("Sheet components must be used within <Sheet>");
  return ctx;
}

export function Sheet({
  open,
  onOpenChange,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}) {
  const titleId = useId();
  const descriptionId = useId();

  useBodyScrollLock(open);
  useEscapeKey(() => onOpenChange(false), open);

  if (!open) return null;

  return (
    <SheetContext.Provider value={{ open, onOpenChange, titleId, descriptionId }}>
      {children}
    </SheetContext.Provider>
  );
}

/** Slides up from the bottom; the handle and the `SheetHeader` drag it down to close it. */
export function SheetContent({
  className,
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  const { onOpenChange, titleId, descriptionId } = useSheet();
  const [entered, setEntered] = useState(false);

  useEffect(() => {
    const id = requestAnimationFrame(() => setEntered(true));
    return () => cancelAnimationFrame(id);
  }, []);

  const close = useCallback(() => onOpenChange(false), [onOpenChange]);

  const [leaving, setLeaving] = useState(false);
  const { drag, handlers } = useDragToClose("[data-sheet-drag]", () => setLeaving(true));

  // A dragged sheet slides out from where it was released before it unmounts.
  const closeRef = useRef(close);
  closeRef.current = close;
  useEffect(() => {
    if (!leaving) return;
    const id = window.setTimeout(() => closeRef.current(), SLIDE_MS);
    return () => window.clearTimeout(id);
  }, [leaving]);

  const shown = entered && !leaving;

  // Portaled so that the overlay escapes ancestors that are transformed, hidden or inert,
  // such as the narrow layout's playlist sheet.
  // z-[60]: above the playlist sheet (z-55)
  return createPortal(
    <div data-overlay className="fixed inset-0 z-[60]" role="presentation">
      <button
        type="button"
        aria-label="Close"
        className={cn(
          "absolute inset-0 bg-black/50 transition-opacity duration-200",
          shown ? "opacity-100" : "opacity-0",
        )}
        onClick={close}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        className={cn(
          "absolute inset-x-0 bottom-0 max-h-[90dvh] overflow-y-auto rounded-t-2xl border-t border-border bg-background pb-safe shadow-xl",
          drag == null && "transition-transform duration-200",
          shown ? "translate-y-0" : "translate-y-full",
          className,
        )}
        style={drag == null ? undefined : { translate: `0 ${drag}px` }}
        {...handlers}
      >
        <SheetHandle data-sheet-drag aria-label="Close" className="w-full" onClick={close} />
        {children}
      </div>
    </div>,
    document.body,
  );
}

export function SheetHeader({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-sheet-drag
      className={cn("touch-none text-left select-none", className)}
      {...rest}
    />
  );
}

export function SheetTitle({ className, ...rest }: HTMLAttributes<HTMLHeadingElement>) {
  const { titleId } = useSheet();
  return (
    <h2 id={titleId} className={cn("text-lg font-semibold tracking-tight", className)} {...rest} />
  );
}

export function SheetDescription({ className, ...rest }: HTMLAttributes<HTMLParagraphElement>) {
  const { descriptionId } = useSheet();
  return (
    <p
      id={descriptionId}
      className={cn("mt-1 text-sm text-muted-foreground", className)}
      {...rest}
    />
  );
}
