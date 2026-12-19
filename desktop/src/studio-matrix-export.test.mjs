import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", output)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error(`Unexpected dependency ${path}`);
    return dependencies[path];
  });
  return module.exports;
}
const matrix = load("studio-matrix");
const { reviewedStudioMatrixExport: exportReviewed } = load("studio-matrix-export", { "./studio-matrix": matrix });
const source = { title: "Review", options: ["A", "B"], criteria: [{ label: "Cost", weight: 2, scores: [3, 4], note: "Local only" }] };
const preview = matrix.renderStudioMatrixMarkdown(source);
assert.equal(exportReviewed(preview, source), preview);
assert.deepEqual(matrix.parseStudioMatrixMarkdown(preview), source);
assert.throws(() => exportReviewed(preview, { ...source, title: "Changed" }), /changed/);
assert.throws(() => exportReviewed(preview, { ...source, criteria: [{ ...source.criteria[0], scores: [0, 4] }] }), /changed/);
assert.throws(() => exportReviewed("", source), /changed/);
assert.throws(() => exportReviewed(preview, { ...source, options: ["A", "A"] }));
console.log("Studio matrix export checks passed");
