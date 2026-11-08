import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { readStoredTheme } from "./use-theme.ts";

const originalWindow = Object.getOwnPropertyDescriptor(globalThis, "window");

function stubStoredValue(value: string | null) {
  Object.defineProperty(globalThis, "window", {
    value: { localStorage: { getItem: () => value } },
    configurable: true,
    writable: true,
  });
}

afterEach(() => {
  if (originalWindow) Object.defineProperty(globalThis, "window", originalWindow);
  else delete (globalThis as { window?: unknown }).window;
});

test("readStoredTheme falls back to system when nothing is stored", () => {
  stubStoredValue(null);
  assert.equal(readStoredTheme(), "system");
});

test("readStoredTheme returns a stored valid preference", () => {
  stubStoredValue("light");
  assert.equal(readStoredTheme(), "light");
});

test("readStoredTheme falls back to system for an invalid stored value", () => {
  stubStoredValue("bogus");
  assert.equal(readStoredTheme(), "system");
});

test("readStoredTheme falls back to system without a window", () => {
  delete (globalThis as { window?: unknown }).window;
  assert.equal(readStoredTheme(), "system");
});
