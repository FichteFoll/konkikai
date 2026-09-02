import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useState,
  type HTMLAttributes,
  type ReactNode,
} from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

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

  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onOpenChange(false);
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onOpenChange]);

  if (!open) return null;

  return (
    <SheetContext.Provider value={{ open, onOpenChange, titleId, descriptionId }}>
      {children}
    </SheetContext.Provider>
  );
}

export function SheetContent({
  side = "bottom",
  className,
  children,
  ...rest
}: HTMLAttributes<HTMLDivElement> & {
  side?: "bottom" | "top";
}) {
  const { onOpenChange, titleId, descriptionId } = useSheet();
  const [entered, setEntered] = useState(false);

  useEffect(() => {
    const id = requestAnimationFrame(() => setEntered(true));
    return () => cancelAnimationFrame(id);
  }, []);

  const close = useCallback(() => onOpenChange(false), [onOpenChange]);

  // z-[60]: above the fixed transport bar (z-50) so sheet content is not covered
  return (
    <div className="fixed inset-0 z-[60]" role="presentation">
      <button
        type="button"
        aria-label="Close"
        className={cn(
          "absolute inset-0 bg-black/50 transition-opacity duration-200",
          entered ? "opacity-100" : "opacity-0",
        )}
        onClick={close}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        className={cn(
          "absolute inset-x-0 max-h-[90dvh] overflow-y-auto border-border bg-background p-4 shadow-xl transition-transform duration-200",
          side === "bottom"
            ? "bottom-0 rounded-t-2xl border-t pb-safe"
            : "top-0 rounded-b-2xl border-b pt-safe",
          entered
            ? "translate-y-0"
            : side === "bottom"
              ? "translate-y-full"
              : "-translate-y-full",
          className,
        )}
        {...rest}
      >
        <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-border" aria-hidden />
        <button
          type="button"
          onClick={close}
          className="absolute top-3 right-3 inline-flex size-9 items-center justify-center rounded-full text-muted-foreground hover:bg-secondary"
          aria-label="Close"
        >
          <X className="size-4" />
        </button>
        {children}
      </div>
    </div>
  );
}

export function SheetHeader({
  className,
  ...rest
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("pr-10 text-left", className)} {...rest} />;
}

export function SheetTitle({
  className,
  ...rest
}: HTMLAttributes<HTMLHeadingElement>) {
  const { titleId } = useSheet();
  return (
    <h2
      id={titleId}
      className={cn("text-lg font-semibold tracking-tight", className)}
      {...rest}
    />
  );
}

export function SheetDescription({
  className,
  ...rest
}: HTMLAttributes<HTMLParagraphElement>) {
  const { descriptionId } = useSheet();
  return (
    <p
      id={descriptionId}
      className={cn("mt-1 text-sm text-muted-foreground", className)}
      {...rest}
    />
  );
}
