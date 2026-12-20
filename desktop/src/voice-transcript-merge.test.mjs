import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./voice-transcript-merge.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { compareVoiceTranscripts: compare, mergeVoiceTranscript: merge } = module.exports;

test("selective changes preserve exact line endings and untouched edits", () => {
  const before = "Opening\r\nOld first\r\nMiddle\r\nOld last\r\n";
  const after = "Opening\r\nNew first\r\nMiddle\r\nNew last\r\n";
  const review = compare(before, after);
  assert.equal(review.changes.length, 2);
  assert.equal(merge(review, [0], before, after), "Opening\r\nNew first\r\nMiddle\r\nOld last\r\n");
  assert.equal(merge(review, [1], before, after), "Opening\r\nOld first\r\nMiddle\r\nNew last\r\n");
  assert.equal(merge(review, [], before, after), before);
  assert.equal(merge(review, [0, 1], before, after), after);
});

test("insertions, deletions, duplicate lines and missing final newlines round-trip", () => {
  for (const [before, after] of [["", "a\n"], ["a\r", ""], ["a\na\nb", "a\nb\na"],
    ["one\ntwo\n", "one\ninsert\ntwo\n"], ["same", "same"], ["x\r\ny", "x\ny\n"]]) {
    const review = compare(before, after);
    assert.equal(merge(review, [], before, after), before);
    assert.equal(merge(review, review.changes.map((_, i) => i), before, after), after);
  }
});

test("stale, invalid and oversized selections fail closed", () => {
  const review = compare("old", "new");
  for (const args of [[[0], "edited", "new"], [[0], "old", "changed"], [[0, 0], "old", "new"],
    [[1], "old", "new"], [[-1], "old", "new"]]) assert.throws(() => merge(review, ...args));
  assert.throws(() => compare("\0", "text"));
  assert.throws(() => compare("a".repeat(100001), ""));
  const large = compare("a\n".repeat(251), "b\n".repeat(251));
  assert.equal(large.wholeTextOnly, true);
  assert.equal(large.changes.length, 1);
  assert.equal(merge(large, [0], large.original, large.proposed), large.proposed);
});
