import { useCallback, useEffect, useState, type ReactNode } from "react";
import { NowPlayingSheet } from "@/components/player/now-playing-sheet";
import { TransportBar } from "@/components/player/transport-bar";
import type { MediaItem } from "@/lib/player/types";

/**
 * The transport bar of narrow remote clients and the now-playing sheet it opens.
 * Owns their open and drag state, so that following a drag does not re-render the app.
 */
export function NowPlayingDock({
  wide,
  item,
  keyVisualUrl,
  onMenuSlot,
  children,
}: {
  /** Whether the wide layout shows now-playing in its left column instead. */
  wide: boolean;
  item: MediaItem | null;
  keyVisualUrl: string | null;
  onMenuSlot: (el: HTMLElement | null) => void;
  /** The now-playing panel shown in the sheet. */
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [pull, setPull] = useState<number | null>(null);
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    if (!wide) return;
    setOpen(false);
    setPull(null);
  }, [wide]);

  return (
    <>
      {/* Mounted at every width, so that it sees `open` turn false when the layout widens. */}
      <NowPlayingSheet
        open={open && !wide}
        pull={wide ? null : pull}
        onClose={close}
        onMenuSlot={onMenuSlot}
      >
        {children}
      </NowPlayingSheet>
      {wide ? null : (
        <TransportBar
          item={item}
          keyVisualUrl={keyVisualUrl}
          expanded={open}
          onExpand={() => setOpen(true)}
          onSwipeUp={() => setOpen(true)}
          onPull={setPull}
        />
      )}
    </>
  );
}
