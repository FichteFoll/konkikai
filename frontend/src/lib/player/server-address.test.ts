import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { parseServerAddress } from "./server-address.ts";

describe("parseServerAddress", () => {
  it("splits a host:port address", () => {
    assert.deepEqual(parseServerAddress("syncplay.pl:8999"), { host: "syncplay.pl", port: 8999 });
  });

  it("trims surrounding whitespace", () => {
    assert.deepEqual(parseServerAddress("  syncplay.pl:8999 "), {
      host: "syncplay.pl",
      port: 8999,
    });
  });

  it("rejects a missing host or port", () => {
    assert.equal(parseServerAddress(""), null);
    assert.equal(parseServerAddress("h"), null);
    assert.equal(parseServerAddress(":1"), null);
  });

  it("rejects ports outside 1-65535 and non-integer ports", () => {
    assert.equal(parseServerAddress("h:0"), null);
    assert.equal(parseServerAddress("h:70000"), null);
    assert.equal(parseServerAddress("h:x"), null);
    assert.equal(parseServerAddress("h:1.5"), null);
  });

  it("rejects line breaks", () => {
    assert.equal(parseServerAddress("h:1\nx"), null);
    assert.equal(parseServerAddress("x\nh:1"), null);
  });
});
