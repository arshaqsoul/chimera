import assert from "node:assert/strict";
import { test } from "node:test";
import { gzipSync } from "node:zlib";
import { fnv1a, matchEntries, searchWords, unpack } from "./shards.ts";

test("hash matches the exporter", () => {
  // the same vectors are asserted in tests/test_snapshot.py
  assert.equal(fnv1a(""), 2166136261);
  assert.equal(fnv1a("chimera"), 671984394);
  assert.equal(fnv1a("é中"), 1015332088);
});

test("words are split like the exporter", () => {
  assert.deepEqual(searchWords("Ternary Quantisation, für GPT-4!"), ["ternary", "quantisation", "fur", "gpt"]);
});

test("a shard reads whether or not the server already unzipped it", async () => {
  const json = JSON.stringify({ a: 1 });
  assert.deepEqual(await unpack(new Uint8Array(gzipSync(json))), { a: 1 });
  assert.deepEqual(await unpack(new TextEncoder().encode(json)), { a: 1 });
});

test("search results hold every word, whichever list they came from", () => {
  const rare = { t: { ternary: [0, 1] }, p: [["a", "Ternary weights", "", "Ada", ""], ["b", "Ternary logic", "", "Bo", ""]] };
  const common = { t: { weights: [0] }, p: [["c", "Other weights", "", "Cy", ""]] };
  const got = matchEntries(["weights", "ternary"], [common, rare] as never);
  assert.deepEqual(got.map((e) => e[0]), ["a"]);
  assert.deepEqual(matchEntries(["tern"], [rare] as never).map((e) => e[0]), ["a", "b"]);
});
