import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./backup-diagnosis-navigation.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { diagnosisPageOffset } = module.exports;
assert.equal(diagnosisPageOffset(0, 50, "next"), 50);
assert.equal(diagnosisPageOffset(50, null, "previous"), 0);
assert.equal(diagnosisPageOffset(100, 150, "previous"), 50);
assert.equal(diagnosisPageOffset(0, null, "previous"), null);
assert.equal(diagnosisPageOffset(50, 200, "next"), null);
assert.equal(diagnosisPageOffset(1000, 1050, "next"), null);
assert.equal(diagnosisPageOffset(3, 53, "next"), null);
