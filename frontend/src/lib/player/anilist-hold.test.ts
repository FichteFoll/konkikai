import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { shouldAddHold } from "./anilist-hold.ts";

const remote = { local: false, loggedIn: true };

describe("shouldAddHold", () => {
  it("never adds a hold from the host UI", () => {
    assert.equal(
      shouldAddHold({
        local: true,
        loggedIn: true,
        sync: { enabled: true, heldHere: false, offEpoch: 0 },
        memory: { held: true, offEpoch: 0 },
      }),
      false,
    );
  });

  it("adds no hold when logged out or without a sync state", () => {
    assert.equal(
      shouldAddHold({
        local: false,
        loggedIn: false,
        sync: { enabled: true, heldHere: false, offEpoch: 0 },
        memory: { held: true, offEpoch: 0 },
      }),
      false,
    );
    assert.equal(
      shouldAddHold({ ...remote, sync: null, memory: { held: true, offEpoch: 0 } }),
      false,
    );
  });

  it("adds no second hold when this tab already holds", () => {
    assert.equal(
      shouldAddHold({
        ...remote,
        sync: { enabled: true, heldHere: true, offEpoch: 2 },
        memory: { held: true, offEpoch: 2 },
      }),
      false,
    );
  });

  it("follows an account that is on elsewhere", () => {
    assert.equal(
      shouldAddHold({
        ...remote,
        sync: { enabled: true, heldHere: false, offEpoch: 0 },
        memory: null,
      }),
      true,
    );
  });

  it("re-adds the hold on a reload whose status precedes the old beacon", () => {
    assert.equal(
      shouldAddHold({
        ...remote,
        sync: { enabled: true, heldHere: false, offEpoch: 3 },
        memory: { held: true, offEpoch: 3 },
      }),
      true,
    );
  });

  it("re-adds the hold on a reload whose old beacon came first", () => {
    assert.equal(
      shouldAddHold({
        ...remote,
        sync: { enabled: false, heldHere: false, offEpoch: 3 },
        memory: { held: true, offEpoch: 3 },
      }),
      true,
    );
  });

  it("stays off when the account was switched off while the tab was away", () => {
    assert.equal(
      shouldAddHold({
        ...remote,
        sync: { enabled: false, heldHere: false, offEpoch: 4 },
        memory: { held: true, offEpoch: 3 },
      }),
      false,
    );
  });

  it("stays off when the tab did not hold before", () => {
    assert.equal(
      shouldAddHold({
        ...remote,
        sync: { enabled: false, heldHere: false, offEpoch: 3 },
        memory: { held: false, offEpoch: 3 },
      }),
      false,
    );
    assert.equal(
      shouldAddHold({
        ...remote,
        sync: { enabled: false, heldHere: false, offEpoch: 0 },
        memory: null,
      }),
      false,
    );
  });
});
