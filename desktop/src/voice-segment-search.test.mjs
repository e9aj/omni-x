import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
const src = readFileSync(new URL("./voice-segment-search.ts", import.meta.url), "utf8");
const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const mod = { exports: {} }; new Function("module", "exports", js)(mod, mod.exports);
const find = mod.exports.findVoiceSegments;
test("search retains original segment identities and timestamps", () => {
  const segments = [{ text: "Budget", start: 0, end: 2 }, { text: "Next", start: 2, end: 3 }, { text: "budget review", start: 3, end: 5 }];
  assert.deepEqual(find(segments, " BUDGET ").map(item => [item.index, item.segment.start]), [[0, 0], [2, 3]]);
  assert.equal(find(segments, "").length, 3);
  assert.equal(find(segments, "missing").length, 0);
  assert.throws(() => find(segments, "x".repeat(201)));
});
