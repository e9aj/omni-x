import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (key) => dependencies[key]);
  return module.exports;
}
const matrixModule = load("./studio-matrix.ts");
const { previewMatrixWeight: preview, reviewedMatrixWeight: reviewed } = load("./studio-matrix-scenario.ts", { "./studio-matrix": matrixModule });
const matrix = { title: "Fixture", options: ["A", "B"], criteria: [
  { label: "Speed", weight: 1, scores: [5, 1], note: "" },
  { label: "Quality", weight: 2, scores: [1, 4], note: "" },
] };
const original = JSON.stringify(matrix);
const result = preview(matrix, 0, 3);
assert.deepEqual(result.beforeLeaders, ["B"]);
assert.deepEqual(result.afterLeaders, ["A"]);
assert.equal(result.before[0].weighted, 7);
assert.equal(result.after[0].weighted, 17);
assert.deepEqual(reviewed(result, matrix), { criterion: 0, weight: 3 });
assert.equal(JSON.stringify(matrix), original);
assert.throws(() => reviewed(result, { ...matrix, title: "Changed" }), /changed/);
assert.throws(() => reviewed({ ...result, weight: 5 }, matrix), /changed/);
assert.throws(() => preview(matrix, 0, 6));
const tie = preview({ ...matrix, criteria: [{ label: "Same", weight: 1, scores: [3, 3], note: "" }] }, 0, 5);
assert.deepEqual(tie.afterLeaders, ["A", "B"]);
console.log("matrix scenario checks passed");
