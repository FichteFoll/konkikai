import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { LEGACY_STORAGE_KEYS, migrateLegacyStorage } from "./legacy-storage.ts";

function memoryStorage(initial: Record<string, string> = {}) {
  const items = new Map(Object.entries(initial));
  return {
    items,
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => {
      items.set(key, value);
    },
    removeItem: (key: string) => {
      items.delete(key);
    },
  };
}

describe("migrateLegacyStorage", () => {
  it("maps the old settings and theme keys", () => {
    assert.equal(LEGACY_STORAGE_KEYS["playerctl-web-settings-v1"], "konkikai-settings-v1");
    assert.equal(LEGACY_STORAGE_KEYS["playerctl-theme"], "konkikai-theme");
    assert.equal(LEGACY_STORAGE_KEYS["pctl-browser-id"], "konkikai-browser-id");
  });

  it("moves an old value to the new key and removes the old key", () => {
    const storage = memoryStorage({ "playerctl-theme": "dark" });
    migrateLegacyStorage(storage);
    assert.equal(storage.items.get("konkikai-theme"), "dark");
    assert.equal(storage.items.has("playerctl-theme"), false);
  });

  it("keeps an existing new value and still removes the old key", () => {
    const storage = memoryStorage({ "playerctl-theme": "dark", "konkikai-theme": "light" });
    migrateLegacyStorage(storage);
    assert.equal(storage.items.get("konkikai-theme"), "light");
    assert.equal(storage.items.has("playerctl-theme"), false);
  });

  it("leaves the storage unchanged when no old key is present", () => {
    const storage = memoryStorage({ "konkikai-theme": "light", other: "x" });
    migrateLegacyStorage(storage);
    assert.deepEqual([...storage.items], [
      ["konkikai-theme", "light"],
      ["other", "x"],
    ]);
  });

  it("migrates the other keys when reading one of them throws", () => {
    const storage = memoryStorage({
      "playerctl-theme": "dark",
      "pctl-browser-id": "abc",
    });
    const getItem = storage.getItem;
    storage.getItem = (key: string) => {
      if (key === "playerctl-theme") throw new Error("SecurityError");
      return getItem(key);
    };
    migrateLegacyStorage(storage);
    assert.equal(storage.items.get("konkikai-browser-id"), "abc");
    assert.equal(storage.items.has("pctl-browser-id"), false);
    assert.equal(storage.items.has("konkikai-theme"), false);
  });
});
