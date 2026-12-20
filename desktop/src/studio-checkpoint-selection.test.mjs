import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const src = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const mod = { exports: {} }; cache.set(name, mod.exports);
  new Function("module", "exports", "require", js)(mod, mod.exports, dep => load(dep.slice(2)));
  return mod.exports;
}
const checkpoints = load("studio-draft-checkpoints");
const { restoreStudioDraftRanges } = load("studio-checkpoint-selection");
test("selectively restores body while preserving current draft and title", () => {
  const previous = { title: "Old", content: "a\nold A\nseparator\nold B", origin: "local", sourcePath: "" };
  const current = { ...previous, title: "Current", content: "a\nnew A\nseparator\nnew B" };
  const history = checkpoints.captureStudioDraft([], previous);
  const review = checkpoints.reviewStudioDraftRestore(history, 1, current);
  const result = restoreStudioDraftRanges(history, review, current, [0]);
  assert.equal(result.draft.content, "a\nold A\nseparator\nnew B");
  assert.equal(result.draft.title, "Current");
  assert.deepEqual(result.history[1].draft, current);
  assert.throws(() => restoreStudioDraftRanges(history, review, { ...current, title: "Changed" }, [0]));
});
