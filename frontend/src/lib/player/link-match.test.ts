import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { canMatch, linkTitleChanged, rowsBySource, shownLinkTitle } from "./link-match.ts";
import { pathToMediaItem } from "./playlist-items.ts";

const FILE = { ...pathToMediaItem("/x/Berserk 01.mkv"), title: "Berserk" };
const BARE = pathToMediaItem("https://www.youtube.com/watch?v=abc");
const PLACEHOLDER = { ...BARE, title: "YouTube video", videoLink: true, titleResolved: false };
const RESOLVED = { ...PLACEHOLDER, title: "Berserk Episode 1", titleResolved: true };

describe("canMatch", () => {
  it("is true for a file", () => {
    assert.equal(canMatch(FILE), true);
  });

  it("is false for a link while its title is a placeholder", () => {
    assert.equal(canMatch(PLACEHOLDER), false);
  });

  it("is true for a link once its title is known", () => {
    assert.equal(canMatch(RESOLVED), true);
  });
});

describe("linkTitleChanged", () => {
  it("is false for a file, whatever its title", () => {
    assert.equal(linkTitleChanged(FILE, {}), false);
    assert.equal(linkTitleChanged(FILE, { linkTitle: "Other" }), false);
  });

  it("is false for a placeholder", () => {
    assert.equal(linkTitleChanged(PLACEHOLDER, undefined), false);
    assert.equal(linkTitleChanged(PLACEHOLDER, { linkTitle: "Berserk Episode 1" }), false);
  });

  it("is true when the title arrives", () => {
    assert.equal(linkTitleChanged(RESOLVED, undefined), true);
    assert.equal(linkTitleChanged(RESOLVED, {}), true);
  });

  it("is false for the title the link was matched with", () => {
    assert.equal(linkTitleChanged(RESOLVED, { linkTitle: "Berserk Episode 1" }), false);
  });

  it("is true for another title", () => {
    assert.equal(linkTitleChanged(RESOLVED, { linkTitle: "Berserk Episode 2" }), true);
  });
});

describe("the title a matched link was asked with", () => {
  const MATCHED = { ...RESOLVED, title: "Berserk", episodeLabel: "EP05" };
  const prior = { linkTitle: shownLinkTitle(MATCHED) };

  it("has changed when only the episode did", () => {
    assert.equal(linkTitleChanged({ ...MATCHED, episodeLabel: "EP06" }, prior), true);
    assert.equal(linkTitleChanged({ ...MATCHED, episodeLabel: undefined }, prior), true);
  });

  it("has not changed for the same series and episode", () => {
    assert.equal(linkTitleChanged({ ...MATCHED }, prior), false);
  });

  it("is not kept for a file", () => {
    assert.equal(shownLinkTitle({ ...FILE, episodeLabel: "EP01" }), undefined);
  });
});

describe("rowsBySource", () => {
  it("prefers the row that knows the title of a link in several lists", () => {
    for (const items of [
      [BARE, PLACEHOLDER, RESOLVED],
      [RESOLVED, PLACEHOLDER, BARE],
    ]) {
      assert.deepEqual([...rowsBySource(items).values()], [RESOLVED]);
    }
  });

  it("prefers a placeholder over a row the backend has not described yet", () => {
    assert.deepEqual([...rowsBySource([PLACEHOLDER, BARE]).values()], [PLACEHOLDER]);
  });

  it("keeps the first of two known titles", () => {
    const other = { ...RESOLVED, title: "Berserk Episode 2" };
    assert.deepEqual([...rowsBySource([RESOLVED, other]).values()], [RESOLVED]);
  });
});
