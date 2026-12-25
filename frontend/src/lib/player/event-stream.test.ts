import { afterEach, describe, it, mock } from "node:test";
import assert from "node:assert/strict";
import {
  currentStreamId,
  isStreamOpen,
  openEventStream,
  shouldPollTopic,
  streamHasTopic,
  subscribeOpen,
  subscribePollState,
  subscribeTopic,
  type StreamTopic,
} from "./event-stream.ts";

type Listener = (event: { data?: string }) => void;

class FakeEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  static instances: FakeEventSource[] = [];

  readonly url: string;
  readyState = FakeEventSource.CONNECTING;
  closed = false;
  private readonly listeners = new Map<string, Listener[]>();

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: Listener): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  close(): void {
    this.closed = true;
    this.readyState = FakeEventSource.CLOSED;
  }

  emit(type: string, data?: string): void {
    if (type === "open") this.readyState = FakeEventSource.OPEN;
    for (const listener of this.listeners.get(type) ?? []) listener({ data });
  }
}

function latest(): FakeEventSource {
  const source = FakeEventSource.instances.at(-1);
  assert.ok(source, "no EventSource was created");
  return source;
}

type Recorded = {
  topics: [StreamTopic, unknown][];
  openChanges: boolean[];
  close: () => void;
};

function open(): Recorded {
  const recorded: Omit<Recorded, "close"> = { topics: [], openChanges: [] };
  const close = openEventStream({
    url: "http://backend.test/api/events?client_id=c1",
    onTopic: (topic, data) => recorded.topics.push([topic, data]),
    onOpenChange: (isOpen) => recorded.openChanges.push(isOpen),
    EventSourceImpl: FakeEventSource as unknown as typeof EventSource,
  });
  return { ...recorded, close };
}

describe("event stream", () => {
  let cleanups: (() => void)[] = [];

  afterEach(() => {
    for (const cleanup of cleanups) cleanup();
    cleanups = [];
    FakeEventSource.instances = [];
  });

  function track(recorded: Recorded): Recorded {
    cleanups.push(recorded.close);
    return recorded;
  }

  it("reports a shutdown event to onShutdown", () => {
    let shutdowns = 0;
    cleanups.push(
      openEventStream({
        url: "http://backend.test/api/events",
        onTopic: () => {},
        onOpenChange: () => {},
        onShutdown: () => (shutdowns += 1),
        EventSourceImpl: FakeEventSource as unknown as typeof EventSource,
      }),
    );

    latest().emit("open");
    latest().emit("shutdown", "{}");

    assert.equal(shutdowns, 1);
  });

  it("connects to the given url", () => {
    track(open());
    assert.equal(latest().url, "http://backend.test/api/events?client_id=c1");
  });

  it("dispatches parsed topic events to onTopic and subscribeTopic listeners", () => {
    const recorded = track(open());
    const statusEvents: unknown[] = [];
    const playlistEvents: unknown[] = [];
    cleanups.push(subscribeTopic("status", (data) => statusEvents.push(data)));
    cleanups.push(subscribeTopic("playlist", (data) => playlistEvents.push(data)));

    latest().emit("open");
    latest().emit("status", '{"result":"Paused","position":30}');
    latest().emit("playlist", '{"playlist":[],"current_item":null}');

    assert.deepEqual(recorded.topics, [
      ["status", { result: "Paused", position: 30 }],
      ["playlist", { playlist: [], current_item: null }],
    ]);
    assert.deepEqual(statusEvents, [{ result: "Paused", position: 30 }]);
    assert.deepEqual(playlistEvents, [{ playlist: [], current_item: null }]);
  });

  it("stops calling a topic listener once it unsubscribed", () => {
    track(open());
    const received: unknown[] = [];
    const unsubscribe = subscribeTopic("chapters", (data) => received.push(data));

    latest().emit("chapters", '{"available":false}');
    unsubscribe();
    latest().emit("chapters", '{"available":true}');

    assert.deepEqual(received, [{ available: false }]);
  });

  it("ignores events with malformed JSON", () => {
    const recorded = track(open());
    const received: unknown[] = [];
    cleanups.push(subscribeTopic("status", (data) => received.push(data)));

    latest().emit("open");
    latest().emit("status", "{not json");
    latest().emit("topics", "[");

    assert.deepEqual(recorded.topics, []);
    assert.deepEqual(received, []);
    assert.equal(streamHasTopic("status"), false);
  });

  it("reports only the topics listed in the last topics event", () => {
    track(open());
    latest().emit("open");
    assert.equal(streamHasTopic("status"), false);

    latest().emit("topics", '{"topics":["playlist","status","unknown"]}');
    assert.equal(streamHasTopic("status"), true);
    assert.equal(streamHasTopic("playlist"), true);
    assert.equal(streamHasTopic("chapters"), false);
    assert.equal(streamHasTopic("room"), false);

    latest().emit("topics", '{"topics":["room"]}');
    assert.equal(streamHasTopic("status"), false);
    assert.equal(streamHasTopic("room"), true);
  });

  it("notifies subscribeOpen listeners when a topics event changes the coverage", () => {
    track(open());
    const seen: [boolean, boolean][] = [];
    cleanups.push(subscribeOpen((isOpen) => seen.push([isOpen, streamHasTopic("status")])));

    latest().emit("open");
    latest().emit("topics", '{"topics":["status"]}');

    assert.deepEqual(seen, [
      [true, false],
      [true, true],
    ]);
  });

  it("keeps the stream id of the last topics event until the stream closes", () => {
    const recorded = track(open());
    latest().emit("open");
    assert.equal(currentStreamId(), null);

    latest().emit("topics", '{"topics":["status"],"stream":"abc"}');
    assert.equal(currentStreamId(), "abc");
    latest().emit("topics", '{"topics":["status"],"stream":5}');
    assert.equal(currentStreamId(), null);
    latest().emit("topics", '{"topics":["status"],"stream":"def"}');
    assert.equal(currentStreamId(), "def");

    latest().emit("error");
    assert.equal(currentStreamId(), null);
    latest().emit("open");
    latest().emit("topics", '{"topics":["status"],"stream":"ghi"}');
    recorded.close();
    assert.equal(currentStreamId(), null);
  });

  it("toggles the open state on open and error, and clears the topics on error", () => {
    const recorded = track(open());
    const seen: boolean[] = [];
    cleanups.push(subscribeOpen((isOpen) => seen.push(isOpen)));
    assert.equal(isStreamOpen(), false);

    latest().emit("open");
    latest().emit("topics", '{"topics":["status"]}');
    assert.equal(isStreamOpen(), true);
    assert.equal(streamHasTopic("status"), true);

    latest().emit("error");
    assert.equal(isStreamOpen(), false);
    assert.equal(streamHasTopic("status"), false);

    latest().emit("open");
    assert.equal(isStreamOpen(), true);
    assert.equal(streamHasTopic("status"), false);

    assert.deepEqual(recorded.openChanges, [true, true, false, true]);
    assert.deepEqual(seen, [true, true, false, true]);
  });

  it("closes the EventSource and the open state with the returned function", () => {
    const recorded = open();
    const source = latest();
    source.emit("open");
    source.emit("topics", '{"topics":["status"]}');

    recorded.close();

    assert.equal(source.closed, true);
    assert.equal(isStreamOpen(), false);
    assert.equal(streamHasTopic("status"), false);
  });

  it("reconnects after the browser gave up on the stream", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    cleanups.push(() => mock.timers.reset());
    track(open());
    const first = latest();

    first.emit("open");
    first.readyState = FakeEventSource.CLOSED;
    first.emit("error");
    assert.equal(FakeEventSource.instances.length, 1);

    mock.timers.tick(5000);
    assert.equal(FakeEventSource.instances.length, 2);
    assert.notEqual(latest(), first);
  });

  it("leaves reconnecting to the browser while it retries by itself", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    cleanups.push(() => mock.timers.reset());
    track(open());

    latest().emit("open");
    latest().readyState = FakeEventSource.CONNECTING;
    latest().emit("error");
    mock.timers.tick(60_000);

    assert.equal(FakeEventSource.instances.length, 1);
  });

  it("does not reconnect once closed", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    cleanups.push(() => mock.timers.reset());
    const recorded = open();

    latest().readyState = FakeEventSource.CLOSED;
    latest().emit("error");
    recorded.close();
    mock.timers.tick(60_000);

    assert.equal(FakeEventSource.instances.length, 1);
  });
});

describe("poll state", () => {
  let cleanups: (() => void)[] = [];
  const realDocument = Object.getOwnPropertyDescriptor(globalThis, "document");

  class FakeDocument {
    visibilityState = "visible";
    private readonly listeners = new Set<() => void>();
    addEventListener(type: string, cb: () => void) {
      if (type === "visibilitychange") this.listeners.add(cb);
    }
    removeEventListener(type: string, cb: () => void) {
      if (type === "visibilitychange") this.listeners.delete(cb);
    }
    setVisibility(state: string) {
      this.visibilityState = state;
      for (const cb of this.listeners) cb();
    }
    get listenerCount() {
      return this.listeners.size;
    }
  }

  function stubDocument(): FakeDocument {
    const doc = new FakeDocument();
    Object.defineProperty(globalThis, "document", { value: doc, configurable: true });
    return doc;
  }

  afterEach(() => {
    for (const cleanup of cleanups) cleanup();
    cleanups = [];
    FakeEventSource.instances = [];
    if (realDocument) Object.defineProperty(globalThis, "document", realDocument);
    else delete (globalThis as { document?: unknown }).document;
  });

  function openStream(): void {
    cleanups.push(
      openEventStream({
        url: "http://backend.test/api/events",
        onTopic: () => {},
        onOpenChange: () => {},
        EventSourceImpl: FakeEventSource as unknown as typeof EventSource,
      }),
    );
  }

  it("polls a topic the stream does not cover while the page is visible", () => {
    stubDocument();
    assert.equal(shouldPollTopic("downloads"), true);
    openStream();
    latest().emit("open");
    latest().emit("topics", '{"topics":["status"]}');
    assert.equal(shouldPollTopic("downloads"), true);
  });

  it("does not poll a topic the open stream lists", () => {
    stubDocument();
    openStream();
    latest().emit("open");
    latest().emit("topics", '{"topics":["downloads"]}');
    assert.equal(shouldPollTopic("downloads"), false);
  });

  it("does not poll while the page is hidden", () => {
    const doc = stubDocument();
    doc.setVisibility("hidden");
    assert.equal(shouldPollTopic("downloads"), false);
    doc.setVisibility("visible");
    assert.equal(shouldPollTopic("downloads"), true);
  });

  it("notifies subscribePollState on visibility and stream changes until unsubscribed", () => {
    const doc = stubDocument();
    let calls = 0;
    const unsubscribe = subscribePollState(() => calls++);
    cleanups.push(unsubscribe);

    doc.setVisibility("hidden");
    assert.equal(calls, 1);
    openStream();
    latest().emit("open");
    assert.equal(calls, 2);

    unsubscribe();
    assert.equal(doc.listenerCount, 0);
    doc.setVisibility("visible");
    latest().emit("topics", '{"topics":["status"]}');
    assert.equal(calls, 2);
  });

  it("works without a document", () => {
    delete (globalThis as { document?: unknown }).document;
    assert.equal(shouldPollTopic("downloads"), true);
    const unsubscribe = subscribePollState(() => {});
    unsubscribe();
  });
});
