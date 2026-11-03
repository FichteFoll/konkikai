import { useCallback, useEffect, useState, type ReactNode } from "react";
import { AudioLines, Captions } from "lucide-react";
import { playerctlApi, type MpvTrack } from "@/lib/player/api";
import {
  isStreamOpen,
  streamHasTopic,
  subscribeOpen,
  subscribeTopic,
} from "@/lib/player/event-stream";
import { cn } from "@/lib/utils";

function TrackSelect({
  label,
  icon,
  tracks,
  value,
  disabled,
  onChange,
}: {
  label: string;
  icon: ReactNode;
  tracks: MpvTrack[];
  value: number | null;
  disabled?: boolean;
  onChange: (id: number | null) => void;
}) {
  return (
    <label className="flex min-w-0 flex-1 items-center gap-2">
      <span
        className="inline-flex size-8 shrink-0 items-center justify-center text-muted-foreground"
        title={label}
      >
        {icon}
        <span className="sr-only">{label}</span>
      </span>
      <select
        className={cn(
          "h-9 min-w-0 flex-1 truncate rounded-lg border border-border bg-secondary/40 px-2 text-sm outline-none",
          "focus:ring-2 focus:ring-playing/40 disabled:opacity-50",
        )}
        value={value == null ? "off" : String(value)}
        disabled={disabled}
        aria-label={label}
        onChange={(e) => {
          const v = e.target.value;
          onChange(v === "off" ? null : Number(v));
        }}
      >
        <option value="off">Off</option>
        {tracks.map((t) => (
          <option key={t.id} value={String(t.id)}>
            {t.label}
          </option>
        ))}
      </select>
    </label>
  );
}

/**
 * Audio / subtitle track pickers via mpv JSON IPC (not playerctl).
 * Hidden when the backend reports no mpv socket.
 */
export function TrackSelects({
  enabled,
  refreshKey,
}: {
  /** Typically true when the selected player looks like mpv. */
  enabled: boolean;
  /** Bump when the playing file may have changed (title / index). */
  refreshKey?: string | number;
}) {
  const [available, setAvailable] = useState(false);
  const [audio, setAudio] = useState<MpvTrack[]>([]);
  const [sub, setSub] = useState<MpvTrack[]>([]);
  const [aid, setAid] = useState<number | null>(null);
  const [sid, setSid] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  const applyPayload = useCallback(
    (data: {
      available?: boolean;
      audio?: MpvTrack[];
      sub?: MpvTrack[];
      aid?: number | null;
      sid?: number | null;
    }) => {
      setAvailable(!!data.available);
      setAudio(data.audio ?? []);
      setSub(data.sub ?? []);
      setAid(data.aid ?? null);
      setSid(data.sid ?? null);
    },
    [],
  );

  const refresh = useCallback(async () => {
    if (!enabled) {
      setAvailable(false);
      return;
    }
    try {
      const data = await playerctlApi.mpvTracks();
      applyPayload(data);
    } catch {
      setAvailable(false);
    }
  }, [enabled, applyPayload]);

  useEffect(() => {
    void refresh();
  }, [refresh, refreshKey]);

  // Streamed `tracks` events replace the light polling (track lists change on
  // file load) while the stream is open and lists the topic.
  useEffect(() => {
    if (!enabled) return;
    let intervalId: number | undefined;
    const syncPolling = () => {
      const streamed = isStreamOpen() && streamHasTopic("tracks");
      if (streamed && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (!streamed && intervalId === undefined) {
        intervalId = window.setInterval(() => void refresh(), 8000);
      }
    };
    syncPolling();
    const unsubscribeTopic = subscribeTopic("tracks", (data) =>
      applyPayload(data as Parameters<typeof applyPayload>[0]),
    );
    const unsubscribeOpen = subscribeOpen(syncPolling);
    return () => {
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, [enabled, refresh, applyPayload]);

  const setTrack = async (type: "audio" | "sub", id: number | null) => {
    // Optimistic
    if (type === "audio") setAid(id);
    else setSid(id);
    setBusy(true);
    try {
      const res = await playerctlApi.mpvSetTrack(type, id);
      if (res.available != null || res.audio) applyPayload(res);
      else void refresh();
    } catch {
      void refresh();
    } finally {
      setBusy(false);
    }
  };

  if (!enabled || !available) return null;

  return (
    <div className="flex min-w-0 items-center gap-3">
      <TrackSelect
        label="Audio"
        icon={<AudioLines className="size-4" aria-hidden />}
        tracks={audio}
        value={aid}
        disabled={busy}
        onChange={(id) => void setTrack("audio", id)}
      />
      <TrackSelect
        label="Subtitles"
        icon={<Captions className="size-4" aria-hidden />}
        tracks={sub}
        value={sid}
        disabled={busy}
        onChange={(id) => void setTrack("sub", id)}
      />
    </div>
  );
}
