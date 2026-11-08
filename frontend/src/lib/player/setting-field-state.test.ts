import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  fieldReducer,
  initialFieldState,
  needsCommit,
  type FieldAction,
  type FieldState,
} from "./setting-field-state.ts";

function run(actions: FieldAction[], state: FieldState = initialFieldState()): FieldState {
  return actions.reduce(fieldReducer, state);
}

describe("setting field state", () => {
  it("starts unloaded with an empty draft that needs no commit", () => {
    const state = initialFieldState();
    assert.equal(state.loaded, false);
    assert.equal(state.draft, "");
    assert.equal(state.status, "idle");
    assert.equal(needsCommit(state), false);
  });

  it("shows a value loaded before any edit", () => {
    const state = run([{ type: "load", value: "a" }]);
    assert.equal(state.draft, "a");
    assert.equal(state.saved, "a");
    assert.equal(state.loaded, true);
  });

  it("keeps a draft typed before the value loaded", () => {
    const state = run([
      { type: "edit", value: "typed" },
      { type: "load", value: "server" },
    ]);
    assert.equal(state.draft, "typed");
    assert.equal(state.saved, "server");
    assert.equal(needsCommit(state), true);
  });

  it("does not commit an unloaded field", () => {
    assert.equal(needsCommit(run([{ type: "edit", value: "typed" }])), false);
  });

  it("does not commit an unchanged draft", () => {
    const state = run([
      { type: "load", value: "a" },
      { type: "edit", value: "b" },
      { type: "edit", value: "a" },
    ]);
    assert.equal(needsCommit(state), false);
  });

  it("stores the server value after a successful save", () => {
    const started = run([
      { type: "load", value: "a" },
      { type: "edit", value: "b " },
      { type: "commitStart" },
    ]);
    assert.equal(started.status, "saving");
    assert.equal(started.committing, "b ");
    assert.equal(needsCommit(started), false);

    const done = fieldReducer(started, { type: "commitOk", value: "b" });
    assert.equal(done.status, "saved");
    assert.equal(done.saved, "b");
    assert.equal(done.draft, "b");
    assert.equal(done.committing, undefined);
    assert.equal(needsCommit(done), false);
  });

  it("keeps the draft and the error after a failed save", () => {
    const state = run([
      { type: "load", value: "a" },
      { type: "edit", value: "b" },
      { type: "commitStart" },
      { type: "commitFail", error: "only the host can change rooms" },
    ]);
    assert.equal(state.status, "error");
    assert.equal(state.error, "only the host can change rooms");
    assert.equal(state.draft, "b");
    assert.equal(state.saved, "a");
    assert.equal(state.committing, undefined);
    assert.equal(needsCommit(state), true);
  });

  it("keeps an edit made while saving", () => {
    const state = run([
      { type: "load", value: "a" },
      { type: "edit", value: "b" },
      { type: "commitStart" },
      { type: "edit", value: "bc" },
      { type: "commitOk", value: "b" },
    ]);
    assert.equal(state.saved, "b");
    assert.equal(state.draft, "bc");
    assert.equal(needsCommit(state), true);
  });

  it("clears the error when the draft is edited again", () => {
    const state = run([
      { type: "load", value: "a" },
      { type: "commitFail", error: "invalid" },
      { type: "edit", value: "b" },
    ]);
    assert.equal(state.status, "idle");
    assert.equal(state.error, undefined);
  });

  it("returns from saved to idle when settled", () => {
    const state = run([
      { type: "load", value: "a" },
      { type: "edit", value: "b" },
      { type: "commitStart" },
      { type: "commitOk", value: "b" },
      { type: "settle" },
    ]);
    assert.equal(state.status, "idle");
  });
});
