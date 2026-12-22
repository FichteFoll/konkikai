import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { settingsTabs } from "./settings-tabs.ts";

describe("settingsTabs", () => {
  it("lists all five tabs in order on the host", () => {
    assert.deepEqual(settingsTabs(true), [
      { id: "device", label: "This device", caption: "Only this browser" },
      { id: "room", label: "Room", caption: "Everyone using this konkikai" },
      { id: "library", label: "Library", caption: "The host computer" },
      {
        id: "anilist",
        label: "AniList",
        caption: "Your login is per browser; the progress rule applies to everyone",
      },
      { id: "audio", label: "Audio output", caption: "The host computer" },
    ]);
  });

  it("leaves out the room and the library on LAN clients", () => {
    assert.deepEqual(
      settingsTabs(false).map((tab) => tab.id),
      ["device", "anilist", "audio"],
    );
  });

  it("keeps the captions on LAN clients", () => {
    const host = new Map(settingsTabs(true).map((tab) => [tab.id, tab]));
    for (const tab of settingsTabs(false)) assert.deepEqual(tab, host.get(tab.id));
  });
});
