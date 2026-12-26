import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { settingsTabs } from "./settings-tabs.ts";

describe("settingsTabs", () => {
  it("lists all six tabs in order on the host", () => {
    assert.deepEqual(settingsTabs({ isLocal: true, hostPlatform: "linux" }), [
      { id: "device", label: "This device", caption: "Only this browser" },
      { id: "room", label: "Room", caption: "Everyone using this konkikai" },
      { id: "library", label: "Library", caption: "The host computer" },
      { id: "playback", label: "Playback", caption: "The host computer" },
      {
        id: "anilist",
        label: "AniList",
        caption: "Your login is per browser; the progress rule applies to everyone",
      },
      { id: "audio", label: "Audio output", caption: "The host computer" },
    ]);
  });

  it("leaves out the room, the library and playback on LAN clients", () => {
    assert.deepEqual(
      settingsTabs({ isLocal: false, hostPlatform: "linux" }).map((tab) => tab.id),
      ["device", "anilist", "audio"],
    );
  });

  it("leaves out the audio output when the host runs Windows", () => {
    assert.deepEqual(
      settingsTabs({ isLocal: true, hostPlatform: "win32" }).map((tab) => tab.id),
      ["device", "room", "library", "playback", "anilist"],
    );
    assert.deepEqual(
      settingsTabs({ isLocal: false, hostPlatform: "win32" }).map((tab) => tab.id),
      ["device", "anilist"],
    );
  });

  it("keeps the captions on LAN clients", () => {
    const host = new Map(settingsTabs({ isLocal: true, hostPlatform: "linux" }).map((tab) => [tab.id, tab]));
    for (const tab of settingsTabs({ isLocal: false, hostPlatform: "linux" }))
      assert.deepEqual(tab, host.get(tab.id));
  });
});
