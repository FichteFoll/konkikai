import assert from "node:assert/strict";
import { test } from "node:test";
import { isFtpHostConfigured } from "./ftp-configured.ts";

test("isFtpHostConfigured is false for empty values", () => {
  assert.equal(isFtpHostConfigured(undefined), false);
  assert.equal(isFtpHostConfigured(null), false);
  assert.equal(isFtpHostConfigured(""), false);
  assert.equal(isFtpHostConfigured("   "), false);
});

test("isFtpHostConfigured is true for a host string", () => {
  assert.equal(isFtpHostConfigured("sftp.example"), true);
  assert.equal(isFtpHostConfigured("  host  "), true);
});
