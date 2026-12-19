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
const matrix = load("studio-matrix");
const { previewStudioMatrixBrain: preview, reopenReviewedStudioMatrix: reopen } =
  load("studio-matrix-brain", { "./studio-matrix": matrix, "./studio-brain-note": load("studio-brain-note") });
const original = { title: "Local review", options: ["A", "B"], criteria: [{ label: "Cost", weight: 2, scores: [3, 4], note: "Fixture" }] };
const text = matrix.renderStudioMatrixMarkdown(original), path = "studio/decision matrix.md";
let reads = 0;
const read = async (selected) => { reads++; assert.equal(selected, path); return { path, content: text }; };
const review = await preview(path, read);
assert.deepEqual(await reopen(review, path, read), original);
assert.equal(reads, 2);
await assert.rejects(reopen(review, path, async () => ({ path, content: matrix.renderStudioMatrixMarkdown({ ...original, title: "Changed" }) })), /changed/);
await assert.rejects(reopen({ ...review, matrix: { ...original, title: "Tampered" } }, path, read), /changed/);
await assert.rejects(preview(path, async () => ({ path: "other.md", content: text })), /verified/);
await assert.rejects(preview(path, async () => ({ path, content: text + "\n" })), /snapshot/);
await assert.rejects(preview(path, read, () => false), /changed/);
for (const invalid of ["../outside.md", "/outside.md", "C:/outside.md", "studio\\note.md", "studio/CON.md", "attachments/a.md", "note.txt"]) {
  const before = reads;
  await assert.rejects(preview(invalid, read), /valid relative/);
  assert.equal(reads, before);
}
console.log("Studio matrix Brain review checks passed");
