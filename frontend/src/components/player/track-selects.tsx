import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  TRACK_BUTTON_CLASS,
  TRACK_BUTTON_SELECTED_CLASS,
  TrackChoiceLabel,
  TrackPicker,
} from "@/components/player/track-picker";
import { konkikaiApi, type MpvTracks } from "@/lib/player/api";
import {
  shouldPollTopic,
  subscribePollState,
  subscribeTopic,
} from "@/lib/player/event-stream";
import {
  trackGroups,
  usesPicker,
  type TrackChoice,
  type TrackKind,
} from "@/lib/player/track-choices";
import { cn } from "@/lib/utils";

/** The field of the payload with the current id of each kind. */
const CURRENT_FIELD = {
  edition: "edition",
  video: "vid",
  audio: "aid",
  sub: "sid",
} as const satisfies Record<TrackKind, keyof MpvTracks>;

function TrackGroup({
  label,
  choices,
  value,
  canTurnOff,
  disabled,
  onChange,
}: {
  label: string;
  choices: readonly TrackChoice[];
  value: number | null;
  canTurnOff: boolean;
  disabled?: boolean;
  onChange: (id: number | null) => void;
}) {
  const picker = usesPicker(choices);
  return (
    <div role="group" aria-label={label} className="min-w-0">
      <div className="mb-1.5 text-[13px] font-medium text-muted-foreground">{label}</div>
      {/* The picker shrinks to stay next to "Off", the buttons wrap. */}
      <div className={cn("flex gap-1.5", !picker && "flex-wrap")}>
        {canTurnOff && (
          <button
            type="button"
            aria-pressed={value == null}
            disabled={disabled}
            onClick={() => onChange(null)}
            className={cn(
              TRACK_BUTTON_CLASS,
              "mr-1.5",
              value == null
                ? TRACK_BUTTON_SELECTED_CLASS
                : "border-dashed bg-transparent text-muted-foreground",
            )}
          >
            Off
          </button>
        )}
        {picker ? (
          <TrackPicker
            label={label}
            choices={choices}
            value={value}
            disabled={disabled}
            onChange={onChange}
          />
        ) : (
          choices.map((choice) => (
            <button
              key={choice.id}
              type="button"
              aria-pressed={value === choice.id}
              title={choice.detail}
              disabled={disabled}
              onClick={() => onChange(choice.id)}
              className={cn(TRACK_BUTTON_CLASS, value === choice.id && TRACK_BUTTON_SELECTED_CLASS)}
            >
              <TrackChoiceLabel choice={choice} />
            </button>
          ))
        )}
      </div>
    </div>
  );
}

/**
 * Quality, video, audio and subtitle track pickers via mpv JSON IPC.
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
  const [tracks, setTracks] = useState<MpvTracks | null>(null);
  const [busy, setBusy] = useState(false);

  const applyPayload = useCallback((data: Partial<MpvTracks>) => {
    setTracks({
      available: !!data.available,
      video: data.video ?? [],
      audio: data.audio ?? [],
      sub: data.sub ?? [],
      vid: data.vid ?? null,
      aid: data.aid ?? null,
      sid: data.sid ?? null,
      editions: data.editions ?? [],
      edition: data.edition ?? null,
    });
  }, []);

  const refresh = useCallback(async () => {
    try {
      const data = await konkikaiApi.mpvTracks();
      applyPayload(data);
    } catch {
      setTracks(null);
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
      applyPayload(data as Partial<MpvTracks>),
    );
    const unsubscribeOpen = subscribePollState(syncPolling);
    return () => {
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, [refresh, applyPayload]);

  const setTrack = async (kind: TrackKind, id: number | null) => {
    // Optimistic
    setTracks((current) => current && { ...current, [CURRENT_FIELD[kind]]: id });
    setBusy(true);
    try {
      const res = await konkikaiApi.mpvSetTrack(kind, id);
      if (res.available != null || res.audio) applyPayload(res);
      else void refresh();
    } catch {
      void refresh();
    } finally {
      setBusy(false);
    }
  };

  if (!tracks?.available) return fallback;

  return (
    <div className="flex min-w-0 flex-col gap-3.5">
      {trackGroups(tracks).map(({ kind, ...group }) => (
        <TrackGroup
          key={kind}
          {...group}
          disabled={busy}
          onChange={(id) => void setTrack(kind, id)}
        />
      ))}
    </div>
  );
}
