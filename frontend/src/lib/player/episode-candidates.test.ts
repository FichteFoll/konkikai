import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  candidateAction,
  candidateStatusLabel,
  offersAddBelow,
  type EpisodeCandidate,
} from "./episode-candidates.ts";

function candidate(overrides: Partial<EpisodeCandidate>): EpisodeCandidate {
  return {
    name: "Show - 01.mkv",
    exact: false,
    local: false,
    partial: false,
    remote_path: null,
    ...overrides,
  };
}

const completeLocal = candidate({ local: true });
const partialWithPath = candidate({
  local: true,
  partial: true,
  remote_path: "/remote/Show - 01.mkv",
});
const partialWithoutPath = candidate({ local: true, partial: true });
const remoteOnly = candidate({ remote_path: "/remote/Show - 01.mkv" });
const exactRemoteOnly = candidate({
  exact: true,
  remote_path: "/remote/Show - 01.mkv",
});

describe("candidateAction", () => {
  it("needs nothing for a complete local file", () => {
    assert.equal(candidateAction(completeLocal), "none");
  });

  it("does not download a complete local file that is also remote", () => {
    assert.equal(candidateAction(candidate({ local: true, remote_path: "/remote/a.mkv" })), "none");
  });

  it("downloads a partial file with a remote path", () => {
    assert.equal(candidateAction(partialWithPath), "download");
  });

  it("cannot act on a partial file without a remote path", () => {
    assert.equal(candidateAction(partialWithoutPath), "unavailable");
  });

  it("downloads a remote-only file", () => {
    assert.equal(candidateAction(remoteOnly), "download");
  });

  it("downloads an exact remote-only file", () => {
    assert.equal(candidateAction(exactRemoteOnly), "download");
  });
});

describe("offersAddBelow", () => {
  it("is false for the exact file", () => {
    assert.equal(offersAddBelow(exactRemoteOnly), false);
  });

  it("is false for an unavailable candidate", () => {
    assert.equal(offersAddBelow(partialWithoutPath), false);
  });

  it("is true for a non-exact local file", () => {
    assert.equal(offersAddBelow(completeLocal), true);
  });

  it("is true for a non-exact remote file", () => {
    assert.equal(offersAddBelow(remoteOnly), true);
  });
});

describe("candidateStatusLabel", () => {
  it("labels a complete local file", () => {
    assert.equal(candidateStatusLabel(completeLocal), "on disk");
  });

  it("labels a partial file with a remote path", () => {
    assert.equal(candidateStatusLabel(partialWithPath), "partial");
  });

  it("labels a partial file without a remote path", () => {
    assert.equal(candidateStatusLabel(partialWithoutPath), "cannot resume");
  });

  it("labels a remote-only file", () => {
    assert.equal(candidateStatusLabel(remoteOnly), "remote");
  });
});
