import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const modules = new Map();
function load(name) {
  if (modules.has(name)) return modules.get(name);
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, path => {
    if (!path.startsWith("./")) throw new Error("Unexpected dependency");
    return load(path.slice(2));
  });
  modules.set(name, module.exports); return module.exports;
}
const { renderStudioMatrixMarkdown } = load("studio-matrix");
const { readStudioMatrixImport } = load("studio-matrix-import");
const { reviewMatrixChanges, reviewedMatrixChanges } = load("studio-matrix-changes");
const previous = { title: "Plan", options: ["A", "B"], criteria: [
  { label: "Cost", weight: 2, scores: [3, 3], note: "Initial" },
  { label: "Speed", weight: 1, scores: [2, 2], note: "" },
] };
const current = { title: "Plan", options: ["B", "A", "C"], criteria: [
  { label: "Cost", weight: 3, scores: [3, 4, 1], note: "Updated <local>" },
  { label: "Risk", weight: 1, scores: [2, 2, 2], note: "" },
] };
function file(text, name = "snapshot.md") {
  const bytes = new TextEncoder().encode(text);
  return { name, size: bytes.length, arrayBuffer: async () => bytes.buffer };
}

test("reports ties, topology and matched input changes with both full snapshots", async () => {
  const selected = await readStudioMatrixImport(file(renderStudioMatrixMarkdown(previous)));
  const review = reviewMatrixChanges(selected, current);
  assert.match(review.report, /A: 8\/15 · joint rank 1 → 14\/20 · rank 1/);
  assert.match(review.report, /B: 8\/15 · joint rank 1 → 11\/20 · rank 2/);
  assert.match(review.report, /C: Absent → 5\/20 · rank 3/);
  assert.match(review.report, /Option added: C/);
  assert.match(review.report, /Criterion removed: Speed/);
  assert.match(review.report, /Criterion added: Risk/);
  assert.match(review.report, /Cost weight: 2 → 3/);
  assert.match(review.report, /Cost · A score: 3\/5 → 4\/5/);
  assert.match(review.report, /Updated &lt;local&gt;/);
  assert.match(review.report, /## Previous inputs/);
  assert.match(review.report, /## Current inputs/);
  assert.deepEqual(current.options, ["B", "A", "C"]);
});

test("rejects wrong titles, hidden formatting and altered snapshots", async () => {
  const selected = await readStudioMatrixImport(file(renderStudioMatrixMarkdown(previous)));
  assert.throws(() => reviewMatrixChanges(selected, { ...current, title: "Other" }), /titles/);
  assert.throws(() => reviewMatrixChanges(selected, { ...current, title: "Plan\u202e" }), /Hidden/);
  assert.throws(() => reviewMatrixChanges({ ...selected, text: selected.text + "extra" }, current));
});

test("reopens exact source and checks current editor and cancellation before staging", async () => {
  const original = file(renderStudioMatrixMarkdown(previous));
  const review = reviewMatrixChanges(await readStudioMatrixImport(original), current);
  assert.equal(await reviewedMatrixChanges(review, original, () => current, () => true), review.report);
  await assert.rejects(reviewedMatrixChanges(review, file(renderStudioMatrixMarkdown({ ...previous, title: "Changed" })), () => current, () => true));
  await assert.rejects(reviewedMatrixChanges(review, original, () => ({ ...current, title: "Plan " }), () => true), /changed/);
  let active = true;
  const delayed = { ...original, arrayBuffer: async () => { active = false; return original.arrayBuffer(); } };
  await assert.rejects(reviewedMatrixChanges(review, delayed, () => current, () => active), /no longer active/);
});
