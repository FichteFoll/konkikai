import { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { RoomJoinControl } from "@/components/player/room-join-control";
import { RoomCard, type RoomUser } from "@/components/player/room-users";
import { useNowPlayingHeading } from "@/components/player/use-now-playing-heading";
import { Button } from "@/components/ui/button";
import { ANILIST_TONE_CLASS } from "@/lib/player/anilist-tones";
import { konkikaiApi } from "@/lib/player/api";
import { isNetworkMediaPath } from "@/lib/player/format";
import { nowPlayingDetail } from "@/lib/player/now-playing-lines";
import { formatFileFacts, ownFileFacts, rawFactsTitle } from "@/lib/player/room-card";
import type { RoomSnapshot } from "@/lib/player/use-room-snapshot";
import { cn } from "@/lib/utils";

/**
 * Local UI in place of the player chrome:
 * room choice, LAN listener, the server's MOTD, the playing item and room users.
 */
export function LocalRoomPanel({
  room,
  anilistInfo,
  anilistLoggedIn,
}: {
  room: RoomSnapshot;
  /** AniList info by source, for the series title and the episode number's colour. */
  anilistInfo: Record<string, AnilistRowInfo>;
  anilistLoggedIn: boolean;
}) {
  const [lanRunning, setLanRunning] = useState(false);
  const [remoteUrls, setRemoteUrls] = useState<string[]>([]);

  const refreshLan = useCallback(
    () =>
      konkikaiApi.lanStatus().then(
        (s) => {
          setLanRunning(!!s.running);
          setRemoteUrls((s.addresses ?? []).map((address) => `https://${address}:${s.port}/`));
        },
        () => {},
      ),
    [],
  );

  useEffect(() => {
    void refreshLan();
  }, [refreshLan]);

  const toggleLan = () => {
    void konkikaiApi.lanStatus().then((s) => {
      const on = !!s?.running;
      void konkikaiApi.setLan(!on).then(refreshLan, refreshLan);
    });
  };

  return (
    <div className="flex shrink-0 flex-col gap-4">
      <div className="flex flex-col gap-2">
        <p className="text-xs text-muted-foreground">Local mode — control playback in mpv</p>
        <RoomJoinControl liveRoom={room.name} liveServer={room.server}>
          <Button
            type="button"
            size="sm"
            variant="outline"
            aria-pressed={lanRunning}
            className={cn(lanRunning && "bg-playing/15 text-playing hover:bg-playing/25")}
            onClick={toggleLan}
          >
            {lanRunning ? (
              <span className="size-1.5 animate-pulse rounded-full bg-playing" aria-hidden />
            ) : null}
            {lanRunning ? "LAN on" : "LAN off"}
          </Button>
        </RoomJoinControl>
        {lanRunning && remoteUrls.length > 0 ? <RemoteAddress urls={remoteUrls} /> : null}
      </div>
      {room.motd ? <RoomMotd motd={room.motd} /> : null}
      <HostNowPlaying
        anilistInfo={anilistInfo}
        anilistLoggedIn={anilistLoggedIn}
        users={room.users}
      />
      <RoomCard users={room.users} lastPause={room.lastPause} />
    </div>
  );
}

/** Where other devices open the remote UI; further addresses of the host are in the tooltip. */
function RemoteAddress({ urls: [url, ...others] }: { urls: string[] }) {
  return (
    <p
      className="text-xs text-muted-foreground"
      title={others.length > 0 ? `Other addresses:\n${others.join("\n")}` : undefined}
    >
      Open on your phone:{" "}
      <span className="inline-block select-all font-mono text-foreground">{url}</span>
    </p>
  );
}

/**
 * The playing item as the playlist names it, its episode title, and its file
 * with the length and size the room compares.
 */
function HostNowPlaying({
  anilistInfo,
  anilistLoggedIn,
  users,
}: {
  anilistInfo: Record<string, AnilistRowInfo>;
  anilistLoggedIn: boolean;
  users: RoomUser[];
}) {
  const { track, title, episodeLabel, subtitle, episodeTone } = useNowPlayingHeading(
    anilistInfo,
    anilistLoggedIn,
  );
  // A URL's subtitle is its host, with the channel of a video link, which the detail line already shows.
  const episodeTitle = track && !isNetworkMediaPath(track.source) ? subtitle : undefined;
  const own = ownFileFacts(users);
  const facts = own ? formatFileFacts(own) : "";
  return (
    <section aria-label="Now playing" className="flex shrink-0 flex-col gap-1 [overflow-wrap:anywhere]">
      <h2 className="text-lg font-black leading-tight tracking-tight">
        {title}
        {episodeLabel ? (
          <span
            className={cn(
              "ml-2 whitespace-nowrap font-mono text-sm font-semibold tracking-normal",
              episodeTone ? ANILIST_TONE_CLASS[episodeTone] : "text-muted-foreground",
            )}
          >
            {episodeLabel}
          </span>
        ) : null}
      </h2>
      {episodeTitle ? <p className="text-sm">{episodeTitle}</p> : null}
      <p className="grid gap-x-4 text-[13px] text-muted-foreground sm:grid-cols-[1fr_auto]">
        <span>{track ? nowPlayingDetail(track) : "Nothing in the playlist"}</span>
        {own && facts ? (
          <span className="whitespace-nowrap tabular-nums" title={rawFactsTitle(own)}>
            {facts}
          </span>
        ) : null}
      </p>
    </section>
  );
}

const DISMISSED_MOTD_KEY = "konkikai-dismissed-motd";

function loadDismissedMotd(): string | null {
  try {
    return localStorage.getItem(DISMISSED_MOTD_KEY);
  } catch {
    return null;
  }
}

/** The server's MOTD until it is dismissed; a different MOTD shows again. */
function RoomMotd({ motd }: { motd: string }) {
  const [dismissed, setDismissed] = useState(loadDismissedMotd);
  if (dismissed === motd) return null;

  const dismiss = () => {
    setDismissed(motd);
    try {
      localStorage.setItem(DISMISSED_MOTD_KEY, motd);
    } catch {
      /* private mode / quota: the dismissal just is not remembered */
    }
  };

  return (
    <div className="shrink-0 rounded-xl border border-border border-l-4 border-l-muted-foreground bg-secondary/40 p-4">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium">Message of the day</h3>
        <Button
          type="button"
          size="icon"
          variant="ghost"
          className="-my-1 size-7 text-muted-foreground"
          aria-label="Dismiss message of the day"
          title="Dismiss"
          onClick={dismiss}
        >
          <X className="size-4" />
        </Button>
      </div>
      <p className="max-h-32 overflow-y-auto whitespace-pre-wrap break-words text-xs text-muted-foreground">
        {motd}
      </p>
    </div>
  );
}
