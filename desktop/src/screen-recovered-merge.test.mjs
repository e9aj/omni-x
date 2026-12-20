import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./screen-recovered-merge.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { compareRecoveredScreenText: compare, mergeRecoveredScreenText: merge } = module.exports;

test("selective merge retains recovered text and exact line endings", () => {
  const baseline = "Heading\r\nOld first\r\nStable\r\nOld last\r\n";
  const current = "Heading\r\nNew first\r\nStable\r\nNew last\r\n";
  const review = compare(baseline, current);
  assert.equal(review.blocks.length, 2);
  assert.equal(merge(review, baseline, current, [1]), "Heading\r\nOld first\r\nStable\r\nNew last\r\n");
  assert.equal(merge(review, baseline, current, [0, 1]), current);
});

test("insertions, deletions, repeated lines and mixed endings remain exact", () => {
  for (const [baseline, current] of [["a\nb\n", "a\nx\nb\n"], ["a\rb\r", "b\r"],
    ["a\na\nb", "a\nb\na"], ["x\r\ny", "x\ny\n"]]) {
    const review = compare(baseline, current);
    assert.equal(merge(review, baseline, current, review.blocks.map((_, i) => i)), current);
  }
});

test("stale, tampered, oversized and invalid selections are rejected", () => {
  const review = compare("before", "after");
  for (const args of [[review, "changed", "after", [0]], [review, "before", "changed", [0]],
    [review, "before", "after", []], [review, "before", "after", [0, 0]], [review, "before", "after", [1]],
    [{ ...review, blocks: [{ before: "before", after: "injected" }] }, "before", "after", [0]]]) assert.throws(() => merge(...args));
  assert.throws(() => compare("a".repeat(20001), "b"));
  assert.throws(() => compare("a\n".repeat(201), "b"));
  assert.throws(() => compare("a\0", "b"));
});
