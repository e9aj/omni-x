import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const modules = {};
function load(name) {
  if (modules[name]) return modules[name].exports;
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} }; modules[name] = module;
  new Function("module", "exports", "require", code)(module, module.exports, path => load(path.replace("./", "")));
  return module.exports;
}
const { selectScreenComparisonPng, currentScreenComparisonPng } = load("screen-png-comparison-selection");
test("prepared selections bind to the exact current preview while file selections remain independent", () => {
  const preview = new Blob(["preview"], { type: "image/png" });
  const sameBytes = new Blob(["preview"], { type: "image/png" });
  const file = new Blob(["saved"], { type: "image/png" });
  const selected = selectScreenComparisonPng(preview, "prepared");
  const saved = selectScreenComparisonPng(file, "file");
  assert.equal(currentScreenComparisonPng(selected, preview), preview);
  assert.equal(currentScreenComparisonPng(selected, sameBytes), null);
  assert.equal(currentScreenComparisonPng(selected, null), null);
  assert.equal(currentScreenComparisonPng(saved, sameBytes), file);
  assert.equal(currentScreenComparisonPng(saved, null), file);
});
test("empty, oversized and unknown selections cannot be compared", () => {
  assert.equal(selectScreenComparisonPng(new Blob(), "file"), null);
  assert.equal(selectScreenComparisonPng(new Blob([new Uint8Array(12_000_001)]), "file"), null);
  assert.equal(currentScreenComparisonPng({ kind: "other", blob: new Blob(["x"]) }, null), null);
  assert.equal(currentScreenComparisonPng(null, null), null);
});
