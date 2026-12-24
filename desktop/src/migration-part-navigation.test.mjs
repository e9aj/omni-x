import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./migration-complete-parts.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { migrationPartIndex: index } = module.exports;
assert.equal(index("1", 40), 0);
assert.equal(index("40", 40), 39);
assert.equal(index("2", 1), null);
for (const value of ["", "0", "01", "-1", "1.5", "1e1", " 1", "41", "Infinity"]) {
  assert.equal(index(value, 40), null);
}
for (const total of [0, 41, NaN, 1.5]) assert.equal(index("1", total), null);
console.log("Migration part navigation checks passed");
