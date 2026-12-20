import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

async function load(path, imports = {}) {
  const source = await readFile(new URL(path, import.meta.url), "utf8");
  let js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  for (const [name, url] of Object.entries(imports)) js = js.replaceAll(`"${name}"`, `"${url}"`);
  const url = "data:text/javascript;base64," + Buffer.from(js).toString("base64");
  return { url, module: await import(url) };
}
const matrix = await load("../src/studio-matrix.ts");
const importer = await load("../src/studio-matrix-import.ts", { "./studio-matrix": matrix.url });
const carry = (await load("../src/studio-matrix-carry.ts", { "./studio-matrix": matrix.url, "./studio-matrix-import": importer.url })).module;
const old = { title: "Choice", options: ["A", "B"], criteria: [
  { label: "Cost", weight: 4, scores: [2, 5], note: "old note" },
  { label: "Time", weight: 2, scores: [4, 3], note: "" },
] };
const target = { title: "Choice", options: ["B", "A"], criteria: [
  { label: "Time", weight: 1, scores: [3, 4], note: "current time" },
  { label: "Cost", weight: 1, scores: [1, 2], note: "current cost" },
] };
function file(text) {
  const bytes = new TextEncoder().encode(text);
  return { name: "matrix.md", size: bytes.byteLength, arrayBuffer: async () => bytes.buffer };
}
const text = matrix.module.renderStudioMatrixMarkdown(old);
const source = await importer.module.readStudioMatrixImport(file(text));

test("matches exact labels across reordering and previews selected arithmetic without mutation", () => {
  const before = JSON.stringify(target);
  const review = carry.reviewMatrixCarry(source, target);
  assert.deepEqual(review.changes.map(x => x.key), ["w:0", "w:1", "s:1:0"]);
  const preview = carry.previewSelectedMatrixCarry(review, ["w:1", "s:1:0"], target);
  assert.deepEqual(preview.next.criteria[1], { label: "Cost", weight: 4, scores: [5, 2], note: "current cost" });
  assert.equal(preview.next.criteria[0].weight, 1);
  assert.deepEqual(preview.after, matrix.module.scoreStudioMatrix(preview.next));
  assert.equal(JSON.stringify(target), before);
  assert.throws(() => carry.previewSelectedMatrixCarry(review, ["w:1", "w:1"], target));
  assert.throws(() => carry.previewSelectedMatrixCarry(review, ["s:9:9"], target));
});

test("rechecks exact source, current controls and preview before applying", async () => {
  const review = carry.reviewMatrixCarry(source, target);
  const preview = carry.previewSelectedMatrixCarry(review, ["w:1"], target);
  const apply = (input, current = target, active = () => true, proposal = preview) =>
    carry.applyReviewedMatrixCarry(review, proposal, input, () => current, active);
  assert.equal((await apply(file(text))).criteria[1].weight, 4);
  await assert.rejects(() => apply(file(text), { ...target, title: "Changed" }));
  await assert.rejects(() => apply(file(matrix.module.renderStudioMatrixMarkdown({ ...old, title: "Changed" }))));
  await assert.rejects(() => apply(file(text), target, () => false));
  await assert.rejects(() => apply(file(text), target, () => true, { ...preview, selected: ["w:0"] }));
});

test("rejects unmatched titles, invalid snapshots and forged comparisons", () => {
  assert.throws(() => carry.reviewMatrixCarry(source, { ...target, title: "Other" }));
  assert.throws(() => carry.reviewMatrixCarry({ ...source, text: text + "extra" }, target));
  const review = carry.reviewMatrixCarry(source, target);
  assert.throws(() => carry.previewSelectedMatrixCarry({ ...review, changes: [] }, ["w:1"], target));
  assert.throws(() => carry.reviewMatrixCarry(source, { ...target, options: ["A", "A"] }));
});
