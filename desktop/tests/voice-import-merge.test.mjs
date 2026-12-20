import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, deps = {}) {
  const source = readFileSync(new URL(`../src/${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, key => {
    if (!(key in deps)) throw Error("Unexpected dependency");
    return deps[key];
  });
  return module.exports;
}
const merge = load("voice-transcript-merge");
const { confirmVoiceImportedMerge: confirm } = load("voice-import-merge", { "./voice-transcript-merge": merge });

test("only the selected imported changes are confirmed against the exact preview", () => {
  const current = "Intro\r\nOld A\r\nMiddle\r\nOld B";
  const imported = "Intro\r\nNew A\r\nMiddle\r\nNew B";
  const review = merge.compareVoiceTranscripts(current, imported);
  const preview = merge.mergeVoiceTranscript(review, [1], current, imported);
  assert.equal(confirm(review, [1], current, imported, preview), "Intro\r\nOld A\r\nMiddle\r\nNew B");
  assert.throws(() => confirm(review, [1], current + "!", imported, preview));
  assert.throws(() => confirm(review, [1], current, imported + "!", preview));
  assert.throws(() => confirm(review, [0], current, imported, preview));
  assert.throws(() => confirm(review, [], current, imported, current));
});

test("a forged comparison cannot change the confirmed output", () => {
  const review = merge.compareVoiceTranscripts("before", "after");
  const forged = { ...review, parts: [{ before: "before", after: "injected" }] };
  assert.throws(() => confirm(forged, [0], "before", "after", "injected"));
  assert.equal(confirm(forged, [0], "before", "after", "after"), "after");
});
