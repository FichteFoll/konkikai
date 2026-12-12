import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { defaultInfoTab, infoTabs, resolveInfoTab } from "./info-tabs.ts";

describe("infoTabs", () => {
  it("lists Up next, Series, Chapters, Room and Tracks in the narrow layout", () => {
    assert.deepEqual(infoTabs("narrow"), [
      { id: "up-next", label: "Up next" },
      { id: "series", label: "Series" },
      { id: "chapters", label: "Chapters" },
      { id: "room", label: "Room" },
      { id: "tracks", label: "Tracks" },
    ]);
  });

  it("leaves out Up next in the wide layout", () => {
    assert.deepEqual(
      infoTabs("wide").map((tab) => tab.id),
      ["series", "chapters", "room", "tracks"],
    );
  });
});

describe("defaultInfoTab", () => {
  it("is Up next in the narrow layout", () => {
    assert.equal(defaultInfoTab("narrow"), "up-next");
  });

  it("is Series in the wide layout", () => {
    assert.equal(defaultInfoTab("wide"), "series");
  });
});

describe("resolveInfoTab", () => {
  it("shows the stored tab when the layout has it", () => {
    assert.equal(resolveInfoTab("narrow", "up-next"), "up-next");
    assert.equal(resolveInfoTab("wide", "room"), "room");
  });

  it("falls back to the default when the layout lacks the stored tab", () => {
    assert.equal(resolveInfoTab("wide", "up-next"), "series");
  });

  it("falls back to the default for an unknown tab", () => {
    assert.equal(resolveInfoTab("narrow", "log"), "up-next");
    assert.equal(resolveInfoTab("wide", "log"), "series");
  });

  it("falls back to the default when nothing is stored", () => {
    assert.equal(resolveInfoTab("narrow", undefined), "up-next");
    assert.equal(resolveInfoTab("wide", undefined), "series");
  });
});
