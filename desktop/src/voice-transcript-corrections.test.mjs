import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./voice-transcript-corrections.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { prepareTranscriptCorrection: prepare, applyTranscriptCorrection: apply } = module.exports;

test("selective corrections preserve unrelated text, literal punctuation and CRLF", () => {
  const source = "Chair: A.*\r\nGuest: A.*\r\nchair: a.*";
  const review = prepare(source, "A.*", "$&");
  assert.equal(review.matches.length, 2);
  assert.equal(apply(review, [1], source, "A.*", "$&"), "Chair: A.*\r\nGuest: $&\r\nchair: a.*");
  assert.equal(apply(review, [1, 0], source, "A.*", "$&"), "Chair: $&\r\nGuest: $&\r\nchair: a.*");
});

test("Unicode offsets and deletions apply only to selected non-overlapping occurrences", () => {
  const source = "🙂 café café café";
  const review = prepare(source, "café", "");
  assert.equal(review.matches[0].start, 3);
  assert.equal(apply(review, [0, 2], source, "café", ""), "🙂  café ");
  assert.equal(prepare("aaaa", "aa", "b").matches.length, 2);
});

test("stale source, changed correction, forged matches and invalid selection fail closed", () => {
  const review = prepare("one one", "one", "two");
  for (const selection of [[], [0, 0], [-1], [2], [0.5]]) assert.throws(() => apply(review, selection, "one one", "one", "two"));
  assert.throws(() => apply(review, [0], "one one!", "one", "two"));
  assert.throws(() => apply(review, [0], "one one", "one", "three"));
  assert.throws(() => apply({ ...review, matches: [{ ...review.matches[0], start: 1 }, review.matches[1]] }, [0], "one one", "one", "two"));
});

test("limits reject oversized sources, searches, matches and results without truncation", () => {
  assert.throws(() => prepare("x".repeat(20_001), "x", "y"));
  assert.throws(() => prepare("x".repeat(101), "x", "y"));
  assert.throws(() => prepare("text", "", "y"));
  assert.throws(() => prepare("text", "text", "line\nbreak"));
  assert.throws(() => prepare("text\0", "text", "y"));
  const source = "x" + "a".repeat(19_999), review = prepare(source, "x", "long");
  assert.throws(() => apply(review, [0], source, "x", "long"));
});
