import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { lookupQueryFromFilename } from "./lookup-query.ts";

describe("lookupQueryFromFilename", () => {
  it("strips the extension and release tags", () => {
    assert.equal(
      lookupQueryFromFilename("[Grp] Some Show - 03 [1080p][AAC].mkv"),
      "Some Show - 03",
    );
  });

  it("turns single dots and underscores into spaces", () => {
    assert.equal(lookupQueryFromFilename("Some.Show_Title.E07.720p.mkv"), "Some Show Title E07");
  });

  it("keeps an ellipsis in the title", () => {
    assert.equal(
      lookupQueryFromFilename("Long Title Here, ... E02 [1080p][Web-DL].mkv"),
      "Long Title Here, ... E02",
    );
    assert.equal(lookupQueryFromFilename("Long Title... E02.mkv"), "Long Title... E02");
  });
});
