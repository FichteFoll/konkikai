import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { filterRecentRooms, formatRoomAddress, parseRoomAddress } from "./room-address.ts";

describe("formatRoomAddress", () => {
  it("omits the default port", () => {
    assert.equal(formatRoomAddress({ server: "syncplay.pl:8999", room: "anime" }), "syncplay.pl/anime");
  });

  it("keeps any other port", () => {
    assert.equal(formatRoomAddress({ server: "syncplay.pl:8997", room: "anime" }), "syncplay.pl:8997/anime");
  });
});

describe("parseRoomAddress", () => {
  it("defaults the port to 8999", () => {
    assert.deepEqual(parseRoomAddress("syncplay.pl/anime"), { server: "syncplay.pl:8999", room: "anime" });
  });

  it("lowercases the host and keeps an explicit port", () => {
    assert.deepEqual(parseRoomAddress(" Syncplay.PL:8997/anime "), { server: "syncplay.pl:8997", room: "anime" });
  });

  it("splits at the first slash", () => {
    assert.deepEqual(parseRoomAddress("host/a/b"), { server: "host:8999", room: "a/b" });
  });

  it("accepts managed rooms", () => {
    assert.deepEqual(parseRoomAddress("host/+r:abc"), { server: "host:8999", room: "+r:abc" });
  });

  it("rejects a missing or empty room", () => {
    assert.equal(parseRoomAddress("host"), null);
    assert.equal(parseRoomAddress("host/"), null);
    assert.equal(parseRoomAddress("host/  "), null);
  });

  it("rejects a missing host", () => {
    assert.equal(parseRoomAddress("/room"), null);
    assert.equal(parseRoomAddress(":8999/room"), null);
  });

  it("rejects an invalid port", () => {
    assert.equal(parseRoomAddress("host:0/r"), null);
    assert.equal(parseRoomAddress("host:65536/r"), null);
    assert.equal(parseRoomAddress("host:x/r"), null);
    assert.equal(parseRoomAddress("host:/r"), null);
  });

  it("rejects a line break", () => {
    assert.equal(parseRoomAddress("host/a\nb"), null);
    assert.equal(parseRoomAddress("host/a\u2028b"), null);
  });
});

describe("filterRecentRooms", () => {
  const pairs = [
    { server: "syncplay.pl:8999", room: "anime" },
    { server: "example.org:8997", room: "Movies" },
  ];

  it("lists every pair until the query was edited", () => {
    assert.deepEqual(filterRecentRooms(pairs, "syncplay.pl/anime", false), pairs);
  });

  it("matches the server, case-insensitively", () => {
    assert.deepEqual(filterRecentRooms(pairs, "EXAMPLE", true), [pairs[1]]);
  });

  it("matches the room, case-insensitively", () => {
    assert.deepEqual(filterRecentRooms(pairs, "movie", true), [pairs[1]]);
  });

  it("matches the displayed form", () => {
    assert.deepEqual(filterRecentRooms(pairs, "pl/an", true), [pairs[0]]);
    assert.deepEqual(filterRecentRooms(pairs, "pl:8999", true), []);
  });

  it("lists every pair for an empty edited query", () => {
    assert.deepEqual(filterRecentRooms(pairs, "  ", true), pairs);
  });
});
