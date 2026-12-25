import { useCallback, useEffect, useState, type ReactNode } from "react";
import { konkikaiApi, type MpvTrack } from "@/lib/player/api";
import {
  shouldPollTopic,
  subscribePollState,
  subscribeTopic,
} from "@/lib/player/event-stream";
import { languageFlag } from "@/lib/player/language-flag";
import { cn } from "@/lib/utils";

function TrackButtons({
  label,
  tracks,
  value,
  disabled,
  onChange,
}: {
  label: string;
  tracks: MpvTrack[];
  value: number | null;
  disabled?: boolean;
  onChange: (id: number | null) => void;
}) {
  const button = "h-8 rounded-md border border-border bg-card px-3 text-sm disabled:opacity-50";
  const selectedClass = "border-foreground bg-foreground font-bold text-background";
  return (
    <div role="group" aria-label={label} className="min-w-0">
      <div className="mb-1.5 text-[13px] font-medium text-muted-foreground">{label}</div>
      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          aria-pressed={value == null}
          disabled={disabled}
          onClick={() => onChange(null)}
          className={cn(
            button,
            "mr-1.5",
            value == null ? selectedClass : "border-dashed bg-transparent text-muted-foreground",
          )}
        >
          Off
        </button>
        {tracks.map((t) => {
          const flag = languageFlag(t.lang);
          return (
            <button
              key={t.id}
              type="button"
              aria-pressed={value === t.id}
              disabled={disabled}
              onClick={() => onChange(t.id)}
              className={cn(button, value === t.id && selectedClass)}
            >
              {flag && (
                <>
                  <span aria-hidden>{flag}</span>{" "}
                </>
              )}
              {t.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/**
 * Audio / subtitle track pickers via mpv JSON IPC.
 * Hidden, or replaced by `fallback`, when the backend reports no mpv socket.
 */
export function TrackSelects({
  refreshKey,
  fallback = null,
}: {
  /** Bump when the playing file may have changed (title / index). */
  refreshKey?: string | number;
  /** Rendered instead while no track list is available. */
  fallback?: ReactNode;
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
    try {
      const data = await konkikaiApi.mpvTracks();
      applyPayload(data);
    } catch {
      setAvailable(false);
    }
  }, [applyPayload]);

  useEffect(() => {
    void refresh();
  }, [refresh, refreshKey]);

  // Streamed `tracks` events replace the light polling (track lists change on
  // file load) while the stream is open and lists the topic.
  useEffect(() => {
    let intervalId: number | undefined;
    let ready = false;
    const syncPolling = () => {
      const poll = shouldPollTopic("tracks");
      if (!poll && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (poll && intervalId === undefined) {
        intervalId = window.setInterval(() => void refresh(), 8000);
        // Polling resumes after the page was hidden: catch up right away.
        if (ready) void refresh();
      }
    };
    syncPolling();
    ready = true;
    const unsubscribeTopic = subscribeTopic("tracks", (data) =>
      applyPayload(data as Parameters<typeof applyPayload>[0]),
    );
    const unsubscribeOpen = subscribePollState(syncPolling);
    return () => {
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, [refresh, applyPayload]);

  const setTrack = async (type: "audio" | "sub", id: number | null) => {
    // Optimistic
    if (type === "audio") setAid(id);
    else setSid(id);
    setBusy(true);
    try {
      const res = await konkikaiApi.mpvSetTrack(type, id);
      if (res.available != null || res.audio) applyPayload(res);
      else void refresh();
    } catch {
      void refresh();
    } finally {
      setBusy(false);
    }
  };

  if (!available) return fallback;

  return (
    <div className="flex min-w-0 flex-col gap-3.5">
      <TrackButtons
        label="Audio"
        tracks={audio}
        value={aid}
        disabled={busy}
        onChange={(id) => void setTrack("audio", id)}
      />
      <TrackButtons
        label="Subtitles"
        tracks={sub}
        value={sid}
        disabled={busy}
        onChange={(id) => void setTrack("sub", id)}
      />
    </div>
  );
}
