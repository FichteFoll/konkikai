import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { konkikaiApi } from "./api.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

/** Answers every match batch request with one unmatched result per source, recording the batches. */
function stubMatchBatch(batches: string[][], retryAfterOf: (n: number) => number | null) {
  globalThis.fetch = (async (_url: string, init: { body: string }) => {
    const { sources } = JSON.parse(init.body) as { sources: string[] };
    batches.push(sources);
    const results = Object.fromEntries(sources.map((s) => [s, { matched: false, episode: null, target: null }]));
    return new Response(JSON.stringify({ results, retryAfter: retryAfterOf(batches.length) }));
  }) as unknown as typeof fetch;
}

describe("anilistMatchBatch", () => {
  it("asks for at most 1000 sources at a time and merges the answers", async () => {
    const batches: string[][] = [];
    stubMatchBatch(batches, (n) => (n === 2 ? 30 : null));
    const sources = Array.from({ length: 2001 }, (_, i) => `s${i}.mkv`);

    const answer = await konkikaiApi.anilistMatchBatch(sources);

    assert.deepEqual(batches.map((b) => b.length), [1000, 1000, 1]);
    assert.equal(Object.keys(answer.results).length, 2001);
    assert.equal(answer.retryAfter, 30);
  });

  it("asks once for a small list", async () => {
    const batches: string[][] = [];
    stubMatchBatch(batches, () => null);

    const answer = await konkikaiApi.anilistMatchBatch(["a.mkv"]);

    assert.deepEqual(batches, [["a.mkv"]]);
    assert.equal(answer.retryAfter, null);
  });
});
