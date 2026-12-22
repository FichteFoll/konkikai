import { Loader2 } from "lucide-react";

/**
 * Covers the page while the backend is unreachable.
 * The page itself is made `inert` by the caller;
 * this overlay additionally sits above portalled popovers (z-[80]).
 */
export function ConnectionOverlay({ stopped, isLocal }: { stopped: boolean; isLocal: boolean }) {
  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="connection-overlay-title"
      className="fixed inset-0 z-[90] flex items-center justify-center bg-black/60 p-4"
    >
      <div className="flex max-w-sm flex-col items-center gap-3 rounded-lg border border-white/10 bg-neutral-950/90 px-6 py-5 text-center shadow-lg">
        <Loader2 className="size-8 animate-spin text-white/80" aria-hidden />
        <p id="connection-overlay-title" className="text-sm font-medium text-white">
          {stopped ? "konkikai has stopped" : "Reconnecting to backend..."}
        </p>
        <p className="text-xs text-white/70">
          {stopped ? <StoppedHint isLocal={isLocal} /> : <UnreachableHint />}
        </p>
      </div>
    </div>
  );
}

function StoppedHint({ isLocal }: { isLocal: boolean }) {
  if (isLocal) {
    return "mpv or konkikai was closed. Start konkikai again to continue; this page reconnects by itself.";
  }
  return "The host stopped konkikai. This page reconnects when it runs again.";
}

function UnreachableHint() {
  return (
    <>
      Is konkikai running on port 5000? Set{" "}
      <code className="font-mono">VITE_KONKIKAI_API</code> if needed.
    </>
  );
}
