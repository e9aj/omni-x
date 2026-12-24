import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[path];
  });
  return module.exports;
}
const history = load("screen-text-history");
const { previewScreenTextHistory: preview, restoreReviewedScreenTextHistory: restore,
  currentScreenTextHistoryReview: currentReview } =
  load("screen-text-history-review", { "./screen-text-history": history });
let state = history.recordScreenTextChange(null, 4, "original", "redacted");
state = history.recordScreenTextChange(state, 4, "redacted", "excerpt");
const review = preview(state, 4, "excerpt", "undo", 2);
assert.equal(review.target, "original");
assert.equal(state.current, "excerpt");
const restored = restore(review, state, 4, "excerpt");
assert.equal(restored.current, "original");
assert.equal(history.moveScreenTextHistory(restored, 4, "original", "redo").current, "redacted");
const redo = preview(restored, 4, "original", "redo", 2);
assert.equal(restore(redo, restored, 4, "original").current, "excerpt");
assert.throws(() => restore(review, state, 5, "excerpt"), /changed/);
assert.throws(() => restore(review, state, 4, "edited"), /changed/);
assert.throws(() => restore({ ...review, target: "tampered" }, state, 4, "excerpt"), /changed/);
assert.throws(() => preview(state, 4, "excerpt", "undo", 3), /changed/);
assert.throws(() => preview(state, 4, "excerpt", "undo", 0), /available/);
assert.throws(() => preview(state, 4, "excerpt", "undo", 11), /available/);
assert.equal(currentReview(review, state, 4, "excerpt"), review);
assert.equal(currentReview(review, null, 4, "excerpt"), null);
assert.equal(currentReview(review, state, 5, "excerpt"), null);
assert.equal(currentReview(review, state, 4, "edited"), null);
assert.equal(currentReview({ ...review, target: "private stale text" }, state, 4, "excerpt"), null);
console.log("Screenshot text revision review checks passed");
