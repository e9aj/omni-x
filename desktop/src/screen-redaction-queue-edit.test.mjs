import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-redaction-queue-edit.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { previewScreenRegionEdit: preview, screenRegionEditMatches: matches } = module.exports;
const queue = [{ left: 1, top: 2, width: 10, height: 12 }, { left: 30, top: 4, width: 5, height: 6 }];
const next = { left: 2, top: 3, width: 12, height: 13 };
const review = preview(queue, 0, next, "blob:fixture", 100, 80);
assert.equal(matches(review, queue, "blob:fixture", 100, 80, next), true);
assert.equal(matches(review, queue, "blob:other", 100, 80, next), false);
assert.equal(matches(review, queue, "blob:fixture", 101, 80, next), false);
assert.equal(matches(review, [queue[0]], "blob:fixture", 100, 80, next), false);
assert.equal(matches(review, queue, "blob:fixture", 100, 80, { ...next, left: 3 }), false);
assert.deepEqual(queue[0], { left: 1, top: 2, width: 10, height: 12 });
for (const candidate of [{ ...next, left: -1 }, { ...next, width: 0 }, { ...next, top: 0.5 },
  { ...next, width: 100 }, { ...next, extra: 1 }, { height: 6, width: 5, top: 4, left: 30 }]) {
  assert.throws(() => preview(queue, 0, candidate, "blob:fixture", 100, 80));
}
assert.throws(() => preview(queue, 2, next, "blob:fixture", 100, 80));
assert.throws(() => preview(queue, 0, next, "", 100, 80));
assert.throws(() => preview(queue, 0, next, "blob:fixture", 2000, 2000));
console.log("Screen redaction queue adjustment checks passed");
