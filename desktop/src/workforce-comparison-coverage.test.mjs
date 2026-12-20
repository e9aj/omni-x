import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-comparison-coverage.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { comparisonCoverage } = module.exports;
const coverage = { left: { unusable_metadata: 1, no_matching_scope: 2, surplus_in_scope: 0 },
  right: { unusable_metadata: 0, no_matching_scope: 0, surplus_in_scope: 1 } };
assert.deepEqual(comparisonCoverage(coverage, 3, 1), coverage);
assert.equal(comparisonCoverage(coverage, 2, 1), null);
assert.equal(comparisonCoverage(null, 0, 0), null);
assert.equal(comparisonCoverage({ ...coverage, left: { ...coverage.left, unusable_metadata: -1 } }, 1, 1), null);
assert.equal(comparisonCoverage({ ...coverage, right: { surplus_in_scope: 1 } }, 3, 1), null);
