/**
 * Keeping the store in sync with the backend: the event stream, and polls
 * for whatever it does not currently stream.
 */
import { eventsUrl, konkikaiApi, refreshClientDeviceHint, type PlayerStatus } from "./api";
import { openEventStream, streamHasTopic, type StreamTopic } from "./event-stream";
import { grantLocalTrust } from "./local-trust";
import { noteCapabilities } from "./open-external";
import { isMpvPlayer } from "./player-runtime";
import {
  applyChapterListPayload,
  applyPlaylistPayload,
  applyStatusPayload,
  notePollFailure,
  statusRequests,
  type MpvChaptersPayload,
  type PlaylistPayload,
} from "./server-samples";
import { usePlayerStore } from "./store";

function applyStreamStatus(data: unknown): void {
  const id = usePlayerStore.getState().selectedPlayer;
  if (!isMpvPlayer(id)) return;
  const snap = data as PlayerStatus & { available?: boolean };
  // The status poll gets a 400 when mpv is unavailable; count it the same way.
  if (snap.available === false) {
    notePollFailure(usePlayerStore);
    return;
  }
  // A status poll still in flight carries an older sample than this event.
  statusRequests.seq += 1;
  applyStatusPayload(usePlayerStore, id, snap);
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
    case "chapters": {
      const id = usePlayerStore.getState().selectedPlayer;
      if (isMpvPlayer(id)) applyChapterListPayload(usePlayerStore, id, data as MpvChaptersPayload);
      break;
    }
  }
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
  void store.refreshPlayers();
  void store.refreshSelected();
  void store.refreshPlaylist();
  void store.refreshChapters();

  const getState = usePlayerStore.getState;
  const statusPoll = newPoll(() => void getState().refreshSelected());
  const playlistPoll = newPoll(() => void getState().refreshPlaylist());
  const playersPoll = newPoll(() => void getState().refreshPlayers());
  const chaptersPoll = newPoll(() => void getState().refreshChapters());

  const isHidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";

  // Polls of streamed topics stop while the stream is open; status keeps a
  // slow poll so that drift no event reports still re-anchors the clock.
  const retimePolls = () => {
    // Hidden tabs: no polling (saves CPU/battery; resume refreshes immediately)
    const visible = !isHidden();
    const polled = (topic: StreamTopic) => visible && !streamHasTopic(topic);
    const statusStreamed = streamHasTopic("status") && isMpvPlayer(getState().selectedPlayer);
    setPollInterval(statusPoll, !visible ? 0 : statusStreamed ? 30_000 : 3000);
    setPollInterval(playlistPoll, polled("playlist") ? 12_000 : 0);
    setPollInterval(playersPoll, visible ? 60_000 : 0);
    setPollInterval(chaptersPoll, polled("chapters") ? 4000 : 0);
  };

  let closeStream: (() => void) | null = null;

  const openStream = () => {
    if (closeStream || isHidden()) return;
    closeStream = openEventStream({
      url: eventsUrl(),
      onTopic: applyStreamTopic,
      onOpenChange: retimePolls,
    });
  };

  const stopStream = () => {
    const close = closeStream;
    closeStream = null;
    close?.();
  };

  openStream();
  retimePolls();

  const unsubscribeSelection = usePlayerStore.subscribe((state, prev) => {
    if (state.selectedPlayer === prev.selectedPlayer) return;
    retimePolls();
    // The chapter poll that would pick up the new player is off while streamed.
    if (streamHasTopic("chapters")) void state.refreshChapters();
    // refreshPlayers() switches players without fetching a sample, and the
    // slowed status poll would leave the new runtime stale for up to 30s.
    // Deferred, so that a refreshSelected() started by selectPlayer() wins.
    if (streamHasTopic("status") && isMpvPlayer(state.selectedPlayer)) {
      const seqAtChange = statusRequests.seq;
      queueMicrotask(() => {
        if (statusRequests.seq === seqAtChange) void getState().refreshSelected();
      });
    }
  });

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
      void s.refreshSelected();
      void s.refreshPlaylist();
      void s.refreshChapters();
      openStream();
      retimePolls();
      resumeRefreshTimer = window.setTimeout(
        () => void getState().refreshSelected(),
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
    unsubscribeSelection();
    stopStream();
    for (const poll of [statusPoll, playlistPoll, playersPoll, chaptersPoll]) {
      window.clearInterval(poll.timer);
    }
  };
}
