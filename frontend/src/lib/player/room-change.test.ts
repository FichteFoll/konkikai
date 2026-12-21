import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { roomChangeMessage } from "./room-change.ts";

const lobby = { name: "lobby", server: "syncplay.pl:8999" };

describe("roomChangeMessage", () => {
  it("stays silent while the room and server are unchanged", () => {
    assert.equal(roomChangeMessage(lobby, { ...lobby }), null);
  });

  it("names the new room and server", () => {
    assert.equal(
      roomChangeMessage(lobby, { name: "anime", server: "syncplay.pl:8999" }),
      "The host joined anime on syncplay.pl:8999",
    );
    assert.equal(
      roomChangeMessage(lobby, { name: "lobby", server: "example.org:1" }),
      "The host joined lobby on example.org:1",
    );
  });

  it("leaves out an unknown server", () => {
    assert.equal(
      roomChangeMessage({ name: "", server: undefined }, { name: "anime", server: undefined }),
      "The host joined anime",
    );
  });

  it("reports leaving", () => {
    assert.equal(roomChangeMessage(lobby, { ...lobby, name: "" }), "The host left the room");
  });
});
