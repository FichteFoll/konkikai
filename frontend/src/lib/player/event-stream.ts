/**
 * Server-Sent Events stream of backend state (`GET /api/events`).
 *
 * The backend first sends a `topics` event listing the topics this client
 * receives, then the current value of each topic, then every change.
 * A stopping backend ends the stream with a `shutdown` event.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
export type StreamTopic =
  | "status"
  | "playlist"
  | "chapters"
  | "tracks"
  | "room"
  | "sync"
  | "anilist"
  | "downloads"
  | "notifications"
  | "parsing"
  | "subplaylists";

const STREAM_TOPICS: readonly StreamTopic[] = [
  "status",
  "playlist",
  "chapters",
  "tracks",
  "room",
  "sync",
  "anilist",
  "downloads",
  "notifications",
  "parsing",
  "subplaylists",
];

// EventSource retries network errors by itself, but gives up for good on an
// HTTP error response, e.g. the dev proxy's 502 while Flask is down.
const RECONNECT_MS = 5000;
const EVENT_SOURCE_CLOSED = 2;

let streamOpen = false;
let streamTopics = new Set<StreamTopic>();
let streamId: string | null = null;
const topicListeners = new Map<StreamTopic, Set<(data: unknown) => void>>();
const openListeners = new Set<(open: boolean) => void>();

/**
 * The id the backend gave the open stream in its `topics` event, which
 * `POST /api/subplaylists/view` names; null while closed.
 */
export function currentStreamId(): string | null {
  return streamId;
}

export function isStreamOpen(): boolean {
  return streamOpen;
}

/** Whether the open stream listed `topic` in its last `topics` event. */
export function streamHasTopic(topic: StreamTopic): boolean {
  return streamOpen && streamTopics.has(topic);
}

export function subscribeTopic(topic: StreamTopic, cb: (data: unknown) => void): () => void {
  let listeners = topicListeners.get(topic);
  if (!listeners) {
    listeners = new Set();
    topicListeners.set(topic, listeners);
  }
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

/**
 * Called on every open/close change and after every `topics` event,
 * so that listeners can re-check `streamHasTopic`.
 */
export function subscribeOpen(cb: (open: boolean) => void): () => void {
  openListeners.add(cb);
  return () => {
    openListeners.delete(cb);
  };
}

export function isPageHidden(): boolean {
  return typeof document !== "undefined" && document.visibilityState === "hidden";
}

/**
 * Whether a fallback poll of `topic` should run:
 * not while the page is hidden, and not while the open stream delivers the topic.
 */
export function shouldPollTopic(topic: StreamTopic): boolean {
  return !isPageHidden() && !streamHasTopic(topic);
}

/** Calls `cb` when `shouldPollTopic` may have changed: stream open/topics changes and page visibility. */
export function subscribePollState(cb: () => void): () => void {
  const unsubscribeOpen = subscribeOpen(cb);
  if (typeof document === "undefined") return unsubscribeOpen;
  document.addEventListener("visibilitychange", cb);
  return () => {
    unsubscribeOpen();
    document.removeEventListener("visibilitychange", cb);
  };
}

function isStreamTopic(value: unknown): value is StreamTopic {
  return STREAM_TOPICS.includes(value as StreamTopic);
}

/** Returns `undefined` for malformed data, which JSON itself cannot produce. */
function parseData(event: MessageEvent): unknown {
  try {
    return JSON.parse(event.data);
  } catch {
    return undefined;
  }
}

export function openEventStream(opts: {
  url: string;
  onTopic: (topic: StreamTopic, data: unknown) => void;
  onOpenChange: (open: boolean) => void;
  onShutdown?: () => void;
  EventSourceImpl?: typeof EventSource;
}): () => void {
  const EventSourceImpl = opts.EventSourceImpl ?? EventSource;
  let source: EventSource;
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined;

  const notifyOpen = () => {
    opts.onOpenChange(streamOpen);
    for (const cb of openListeners) cb(streamOpen);
  };

  const setOpen = (open: boolean) => {
    if (open === streamOpen) return;
    streamOpen = open;
    if (!open) {
      streamTopics = new Set();
      streamId = null;
    }
    notifyOpen();
  };

  const onTopics = (event: MessageEvent) => {
    const data = parseData(event) as { topics?: unknown; stream?: unknown } | undefined;
    if (!data || !Array.isArray(data.topics)) return;
    streamTopics = new Set(data.topics.filter(isStreamTopic));
    streamId = typeof data.stream === "string" ? data.stream : null;
    notifyOpen();
  };

  const onTopicEvent = (topic: StreamTopic, event: MessageEvent) => {
    const data = parseData(event);
    if (data === undefined) return;
    opts.onTopic(topic, data);
    for (const cb of topicListeners.get(topic) ?? []) cb(data);
  };

  const connect = () => {
    source = new EventSourceImpl(opts.url);
    source.addEventListener("open", () => setOpen(true));
    source.addEventListener("error", () => {
      setOpen(false);
      if (source.readyState === EVENT_SOURCE_CLOSED) {
        reconnectTimer = setTimeout(connect, RECONNECT_MS);
      }
    });
    source.addEventListener("topics", onTopics);
    source.addEventListener("shutdown", () => opts.onShutdown?.());
    for (const topic of STREAM_TOPICS) {
      source.addEventListener(topic, (event) => onTopicEvent(topic, event));
    }
  };

  connect();

  return () => {
    clearTimeout(reconnectTimer);
    source.close();
    setOpen(false);
  };
}
