import { Loader2 } from "lucide-react";

/**
 * Covers the page while the backend is unreachable.
 * The page itself is made `inert` by the caller;
 * this overlay additionally sits above portalled popovers (z-[80]).
 */
export function ConnectionOverlay() {
  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="connection-overlay-title"
      className="fixed inset-0 z-[90] flex items-center justify-center bg-black/25 p-4"
    >
      <div className="flex max-w-sm flex-col items-center gap-3 text-center">
        <Loader2 className="size-8 animate-spin text-muted-foreground" aria-hidden />
        <p id="connection-overlay-title" className="text-sm font-medium">
          Reconnecting to backend...
        </p>
        <p className="text-xs text-muted-foreground">
          Is PlayerCTL-Web running on port 5000? Set{" "}
          <code className="font-mono">VITE_PLAYERCTL_API</code> if needed.
        </p>
      </div>
    </div>
  );
}
