/**
 * Keeping the store in sync with the backend: the event stream, and polls
 * for whatever it does not currently stream.
 */
import { eventsUrl, konkikaiApi, refreshClientDeviceHint, type PlayerStatus } from "./api";
import { openEventStream, streamHasTopic, type StreamTopic } from "./event-stream";
import { grantLocalTrust } from "./local-trust";
import { noteCapabilities } from "./open-external";
import {
  applyChapterListPayload,
  applyPlaylistPayload,
  applyStatusPayload,
  statusRequests,
  type MpvChaptersPayload,
  type PlaylistPayload,
} from "./server-samples";
import { usePlayerStore } from "./store";
import { useSubplaylistStore } from "./subplaylist-store";
import { resolveSelectedList } from "./subplaylists";

function applyStreamStatus(data: unknown): void {
  // A status poll still in flight carries an older sample than this event.
  statusRequests.seq += 1;
  applyStatusPayload(usePlayerStore, data as PlayerStatus);
}

function applyStreamTopic(topic: StreamTopic, data: unknown): void {
  if (!data) return;
  switch (topic) {
    case "status":
      applyStreamStatus(data);
      break;
    case "playlist":
      applyPlaylistPayload(usePlayerStore, data as PlaylistPayload);
      break;
    case "chapters":
      applyChapterListPayload(usePlayerStore, data as MpvChaptersPayload);
      break;
    case "subplaylists":
      useSubplaylistStore.getState().applySnapshot(data);
      break;
  }
}

/** Fetch the sub-playlists, renewing the poll view of the shown sub-playlist. */
function refreshSubplaylists(): void {
  const { selectedList, snapshot } = useSubplaylistStore.getState();
  const list = resolveSelectedList(selectedList, snapshot);
  void konkikaiApi.subplaylists(list === "main" ? undefined : list).then(
    (data) => {
      // The stream's events are newer than a poll that was in flight when it opened.
      if (!streamHasTopic("subplaylists")) useSubplaylistStore.getState().applySnapshot(data);
    },
    () => {},
  );
}

let backendSyncUsers = 0;
let stopBackendSync: (() => void) | null = null;

/**
 * Start backend polling and the event stream; returns the matching stop function.
 * Reference counted, so that several shells (or StrictMode re-mounts) share one sync.
 */
export function startPlayerBackendSync(): () => void {
  backendSyncUsers += 1;
  if (backendSyncUsers === 1) stopBackendSync = runPlayerBackendSync();
  let released = false;
  return () => {
    if (released) return;
    released = true;
    backendSyncUsers -= 1;
    if (backendSyncUsers > 0) return;
    stopBackendSync?.();
    stopBackendSync = null;
  };
}

type Poll = { run: () => void; timer: number; ms: number };

function newPoll(run: () => void): Poll {
  return { run, timer: 0, ms: 0 };
}

/** Run `poll` every `ms` (0 = stopped); an unchanged interval keeps its phase. */
function setPollInterval(poll: Poll, ms: number): void {
  if (poll.ms === ms) return;
  window.clearInterval(poll.timer);
  poll.timer = ms > 0 ? window.setInterval(poll.run, ms) : 0;
  poll.ms = ms;
}

const RESUME_TRUST_MS = 2500;
/** Cap how long we shield the bar after a very long freeze. */
const RESUME_TRUST_MAX_MS = 12_000;
/** Hides longer than this get near-max trust on wake. */
const LONG_HIDE_MS = 60_000;

/** When the tab last became hidden (ms epoch); 0 if unknown/visible. */
let hiddenSince = 0;

function runPlayerBackendSync(): () => void {
  refreshClientDeviceHint();

  const store = usePlayerStore.getState();
  void konkikaiApi.capabilities().then(
    (c) => {
      noteCapabilities(c);
      if (typeof c?.local === "boolean") {
        usePlayerStore.setState({ isLocal: c.local });
      }
    },
    () => {},
  );
  void store.refreshStatus();
  void store.refreshPlaylist();
  void store.refreshChapters();
  refreshSubplaylists();

  const getState = usePlayerStore.getState;
  const statusPoll = newPoll(() => void getState().refreshStatus());
  const playlistPoll = newPoll(() => void getState().refreshPlaylist());
  const chaptersPoll = newPoll(() => void getState().refreshChapters());
  const subplaylistsPoll = newPoll(refreshSubplaylists);

  const isHidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";

  // Polls of streamed topics stop while the stream is open; status keeps a
  // slow poll so that drift no event reports still re-anchors the clock.
  const retimePolls = () => {
    // Hidden tabs: no polling (saves CPU/battery; resume refreshes immediately)
    const visible = !isHidden();
    const polled = (topic: StreamTopic) => visible && !streamHasTopic(topic);
    const statusStreamed = streamHasTopic("status");
    setPollInterval(statusPoll, !visible ? 0 : statusStreamed ? 30_000 : 3000);
    setPollInterval(playlistPoll, polled("playlist") ? 12_000 : 0);
    setPollInterval(chaptersPoll, polled("chapters") ? 4000 : 0);
    setPollInterval(subplaylistsPoll, polled("subplaylists") ? 12_000 : 0);
  };

  // Every sample sets `backendOnline`, so clearing the stop here covers all of them.
  const unsubscribeStopped = usePlayerStore.subscribe((s) => {
    if (s.backendOnline && s.backendStopped) usePlayerStore.setState({ backendStopped: false });
  });

  let closeStream: (() => void) | null = null;

  const openStream = () => {
    if (closeStream || isHidden()) return;
    closeStream = openEventStream({
      url: eventsUrl(),
      onTopic: applyStreamTopic,
      onOpenChange: retimePolls,
      // Polls would only notice after several failures.
      onShutdown: () => usePlayerStore.setState({ backendOnline: false, backendStopped: true }),
    });
  };

  const stopStream = () => {
    const close = closeStream;
    closeStream = null;
    close?.();
  };

  openStream();
  retimePolls();

  let resumeRefreshTimer = 0;

  const onVisibility = () => {
    window.clearTimeout(resumeRefreshTimer);
    if (document.visibilityState === "visible") {
      // Invalidate any status response that was in flight while frozen.
      statusRequests.seq += 1;
      const hiddenFor = hiddenSince > 0 ? Date.now() - hiddenSince : 0;
      hiddenSince = 0;
      // Scale trust with dormancy: short hides keep 2.5s; long freezes (or a
      // host restart while the tab slept) need longer before a lone 0:00 sample
      // can rewrite the bar.
      const trustMs =
        hiddenFor >= LONG_HIDE_MS
          ? RESUME_TRUST_MAX_MS
          : Math.min(
              RESUME_TRUST_MAX_MS,
              RESUME_TRUST_MS + Math.floor(hiddenFor / 10),
            );
      grantLocalTrust(trustMs);
      const s = usePlayerStore.getState();
      void s.refreshStatus();
      void s.refreshPlaylist();
      void s.refreshChapters();
      refreshSubplaylists();
      openStream();
      retimePolls();
      resumeRefreshTimer = window.setTimeout(
        () => void getState().refreshStatus(),
        trustMs + 50,
      );
    } else {
      hiddenSince = Date.now();
      stopStream();
      retimePolls();
      // Drop in-flight status so a delayed reply cannot apply after resume.
      statusRequests.seq += 1;
      statusRequests.inFlight = false;
      statusRequests.pending = false;
    }
  };
  document.addEventListener("visibilitychange", onVisibility);

  return () => {
    document.removeEventListener("visibilitychange", onVisibility);
    window.clearTimeout(resumeRefreshTimer);
    stopStream();
    unsubscribeStopped();
    for (const poll of [statusPoll, playlistPoll, chaptersPoll, subplaylistsPoll]) {
      window.clearInterval(poll.timer);
    }
  };
}
