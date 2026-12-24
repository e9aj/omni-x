import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-trial-comparison-request.ts", import.meta.url), "utf8");
const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", output)(module, module.exports);
const { trialComparisonRequestKey: key, trialComparisonRequestIsCurrent: isCurrent } = module.exports;

test("trial evidence response is accepted only for the current proposal context and request", () => {
  const original = key("proposal-a", "trial-a", "a".repeat(64));
  assert.equal(isCurrent(1, 1, original, original), true);
  assert.equal(isCurrent(1, 2, original, original), false);
  assert.equal(isCurrent(1, 1, original, key("proposal-b", "trial-b", "b".repeat(64))), false);
  assert.equal(isCurrent(1, 1, original, key("proposal-a", "trial-a", "c".repeat(64))), false);
  assert.equal(isCurrent(0, 0, original, original), false);
});
