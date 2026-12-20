import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
const cache = new Map();
function load(name) {
  name = name.replace(/\.ts$/, "");
  if (cache.has(name)) return cache.get(name);
  const src = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const mod = { exports: {} }; cache.set(name, mod.exports);
  new Function("module", "exports", "require", js)(mod, mod.exports, dep => {
    if (!dep.startsWith("./")) throw new Error("Unexpected dependency");
    return load(dep.slice(2));
  });
  return mod.exports;
}
const { screenComparisonBoundsFields: fields } = load("screen-comparison-bounds");
test("changed bounds become whole-pixel fields for a new region comparison", () => {
  const result = { width: 20, height: 10, changed: 6, bounds: { left: 3, top: 4, width: 2, height: 3 } };
  assert.deepEqual(fields(result), { left: "3", top: "4", width: "2", height: "3" });
  assert.equal(fields({ ...result, changed: 0, bounds: null }), null);
  assert.throws(() => fields({ ...result, bounds: { ...result.bounds, width: 100 } }));
});
