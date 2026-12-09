import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Volume2, VolumeX } from "lucide-react";
import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";
import { isPageHidden } from "@/lib/player/event-stream";
import { cn } from "@/lib/utils";

type Sink = {
  name: string;
  description: string;
  volume: number;
  muted: boolean;
  default: boolean;
};

/**
 * System playback devices (PulseAudio / PipeWire via pactl on the server).
 * Styled like KDE Connect media-device cards: radio select + volume slider.
 */
export function AudioSettingsPanel({ active }: { active: boolean }) {
  const [loading, setLoading] = useState(false);
  const [available, setAvailable] = useState(true);
  const [message, setMessage] = useState<string | null>(null);
  const [sinks, setSinks] = useState<Sink[]>([]);
  const volTimers = useRef<Map<string, number>>(new Map());

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await konkikaiApi.audioSinks();
      setAvailable(Boolean(res.available));
      setMessage(res.message ?? null);
      setSinks(Array.isArray(res.sinks) ? res.sinks : []);
    } catch (e) {
      setAvailable(false);
      setSinks([]);
      setMessage(e instanceof Error ? e.message : "Could not load audio devices");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!active) return;
    void load();
    const id = window.setInterval(() => {
      if (!isPageHidden()) void load();
    }, 8000);
    const onVisible = () => {
      if (!isPageHidden()) void load();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [active, load]);

  useEffect(() => {
    const timers = volTimers.current;
    return () => {
      for (const t of timers.values()) window.clearTimeout(t);
      timers.clear();
    };
  }, []);

  const selectSink = async (name: string) => {
    // Optimistic default marker
    setSinks((prev) => prev.map((s) => ({ ...s, default: s.name === name })));
    try {
      const res = await konkikaiApi.setAudioDefaultSink(name, true);
      if (res.ok === false) {
        toast.error(res.error || "Could not switch output");
        void load();
        return;
      }
      if (Array.isArray(res.sinks)) setSinks(res.sinks);
      else void load();
    } catch {
      toast.error("Could not switch output");
      void load();
    }
  };

  const scheduleVolume = (name: string, volume: number) => {
    setSinks((prev) =>
      prev.map((s) =>
        s.name === name ? { ...s, volume, muted: volume <= 0 ? s.muted : false } : s,
      ),
    );
    const prev = volTimers.current.get(name);
    if (prev) window.clearTimeout(prev);
    const t = window.setTimeout(() => {
      volTimers.current.delete(name);
      void konkikaiApi.setAudioSinkVolume(name, volume).then(
        (res) => {
          if (res.ok === false) {
            toast.error(res.error || "Could not set volume");
            void load();
          }
        },
        () => {
          toast.error("Could not set volume");
          void load();
        },
      );
    }, 80);
    volTimers.current.set(name, t);
  };

  const toggleMute = async (sink: Sink) => {
    const next = !sink.muted;
    setSinks((prev) => prev.map((s) => (s.name === sink.name ? { ...s, muted: next } : s)));
    try {
      const res = await konkikaiApi.setAudioSinkMute(sink.name, next);
      if (res.ok === false) {
        toast.error(res.error || "Could not mute");
        void load();
      }
    } catch {
      toast.error("Could not mute");
      void load();
    }
  };

  if (loading && sinks.length === 0) {
    return (
      <div className="flex items-center justify-center gap-2 py-6 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" />
        Loading devices…
      </div>
    );
  }

  if (!available) {
    return (
      <p className="rounded-xl bg-secondary/60 px-3 py-3 text-xs text-muted-foreground">
        {message ||
          "System audio control unavailable (pactl / PipeWire not reachable on the server)."}
      </p>
    );
  }

  if (sinks.length === 0) {
    return (
      <p className="rounded-xl bg-secondary/60 px-3 py-3 text-xs text-muted-foreground">
        No playback devices found.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      {sinks.map((sink) => (
        <div
          key={sink.name}
          className={cn(
            "rounded-xl border border-border/50 bg-secondary/40 px-3 py-2.5",
            sink.default && "border-playing/40 bg-playing/5",
          )}
        >
          <button
            type="button"
            className="flex w-full items-center gap-2.5 text-left"
            onClick={() => void selectSink(sink.name)}
          >
            <span
              className={cn(
                "inline-flex size-4 shrink-0 items-center justify-center rounded-full border-2",
                sink.default ? "border-playing bg-playing/20" : "border-muted-foreground/50",
              )}
              aria-hidden
            >
              {sink.default ? <span className="size-2 rounded-full bg-playing" /> : null}
            </span>
            <span className="min-w-0 flex-1 truncate text-sm font-medium">
              {sink.description || sink.name}
            </span>
          </button>
          <div className="mt-2 flex items-center gap-2 pl-0.5">
            <button
              type="button"
              className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-secondary hover:text-foreground"
              aria-label={sink.muted ? "Unmute" : "Mute"}
              onClick={() => void toggleMute(sink)}
            >
              {sink.muted || sink.volume <= 0 ? (
                <VolumeX className="size-4" />
              ) : (
                <Volume2 className="size-4" />
              )}
            </button>
            <input
              type="range"
              min={0}
              max={100}
              step={1}
              value={sink.muted ? 0 : Math.min(100, sink.volume)}
              onChange={(e) => scheduleVolume(sink.name, Number(e.target.value))}
              className="h-1.5 min-w-0 flex-1 cursor-pointer accent-[var(--playing)]"
              aria-label={`Volume for ${sink.description || sink.name}`}
            />
            <span className="w-8 shrink-0 text-right font-mono text-[10px] tabular-nums text-muted-foreground">
              {sink.muted ? "—" : `${Math.min(100, sink.volume)}`}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
}
