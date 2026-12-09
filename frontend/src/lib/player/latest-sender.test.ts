import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { createLatestSender } from "./latest-sender.ts";

function deferredSend() {
  const sent: number[] = [];
  const settlers: Array<{ resolve: () => void; reject: () => void }> = [];
  const send = (value: number) => {
    sent.push(value);
    return new Promise<void>((resolve, reject) => settlers.push({ resolve, reject }));
  };
  return { sent, settlers, send };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));
const sameToTwoDecimals = (a: number, b: number) => a.toFixed(2) === b.toFixed(2);

describe("createLatestSender", () => {
  it("sends the first value at once and only the latest one after it settles", async () => {
    const { sent, settlers, send } = deferredSend();
    const push = createLatestSender(send, sameToTwoDecimals);
    push(1);
    push(2);
    push(3);
    assert.deepEqual(sent, [1]);
    settlers[0].resolve();
    await flush();
    assert.deepEqual(sent, [1, 3]);
  });

  it("drops a pending value equal to the one in flight", async () => {
    const { sent, settlers, send } = deferredSend();
    const push = createLatestSender(send, sameToTwoDecimals);
    push(0.5);
    push(0.6);
    push(0.5);
    settlers[0].resolve();
    await flush();
    assert.deepEqual(sent, [0.5]);
  });

  it("sends the same value again once idle", async () => {
    const { sent, settlers, send } = deferredSend();
    const push = createLatestSender(send, sameToTwoDecimals);
    push(0.5);
    settlers[0].resolve();
    await flush();
    push(0.5);
    assert.deepEqual(sent, [0.5, 0.5]);
  });

  it("keeps sending after a rejected send", async () => {
    const { sent, settlers, send } = deferredSend();
    const push = createLatestSender(send, sameToTwoDecimals);
    push(1);
    push(2);
    settlers[0].reject();
    await flush();
    assert.deepEqual(sent, [1, 2]);
    settlers[1].resolve();
    await flush();
    push(3);
    assert.deepEqual(sent, [1, 2, 3]);
  });
});
