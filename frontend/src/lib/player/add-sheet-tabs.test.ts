import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { addSheetTabs, initialAddSheetTab } from "./add-sheet-tabs.ts";

describe("addSheetTabs", () => {
  it("lists Browse, Path / URL, Progress and Search while logged in", () => {
    assert.deepEqual(addSheetTabs(true), [
      { id: "browse", label: "Browse" },
      { id: "path", label: "Path / URL" },
      { id: "anilist-progress", label: "AniList Progress" },
      { id: "anilist-search", label: "AniList Search" },
    ]);
  });

  it("leaves out AniList tabs while logged out", () => {
    assert.deepEqual(
      addSheetTabs(false).map((tab) => tab.id),
      ["browse", "path"],
    );
  });
});

describe("initialAddSheetTab", () => {
  it("opens the remembered tab", () => {
    assert.equal(initialAddSheetTab(addSheetTabs(true), "path"), "path");
  });

  it("maps the legacy anilist id to Progress", () => {
    assert.equal(initialAddSheetTab(addSheetTabs(true), "anilist"), "anilist-progress");
  });

  it("falls back to Browse when the remembered tab is not shown", () => {
    assert.equal(initialAddSheetTab(addSheetTabs(false), "anilist-progress"), "browse");
  });

  it("falls back to Browse when nothing is remembered", () => {
    assert.equal(initialAddSheetTab(addSheetTabs(true), undefined), "browse");
  });

  it("falls back to Browse for an unknown tab", () => {
    assert.equal(initialAddSheetTab(addSheetTabs(true), "ftp"), "browse");
  });
});
