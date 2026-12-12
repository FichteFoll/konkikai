import { PlayerTransport } from "@/components/player/transport";

/** Transport fixed to the bottom of narrow remote browser clients; desktop/local uses mpv. */
export function TransportBar() {
  return (
    <div
      data-transport-bar
      className="fixed inset-x-0 bottom-0 z-50 border-t border-border bg-background pb-safe"
      style={{ transform: "translateZ(0)" }}
    >
      <div className="flex w-full justify-center px-4 py-2.5">
        <PlayerTransport />
      </div>
    </div>
  );
}
