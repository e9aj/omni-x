import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../src/skill-selection-review.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { requireSkillSelectionReview: validate } = module.exports;

test("rejects malformed and inconsistent selection explanations", () => {
  const valid = { name: "report-review", package_sha256: "a".repeat(64), name_matches: true,
    blockers: [], permission_count: 1, credential_count: 0, runtime_checks_pending: true };
  assert.deepEqual(validate(valid, valid.name), valid);
  for (const bad of [{ name: "other" }, { package_sha256: "bad" }, { blockers: ["unknown"] },
    { blockers: ["no_name_match"] }, { blockers: ["disabled", "disabled"] },
    { credential_count: -1 }, { runtime_checks_pending: false }]) {
    assert.throws(() => validate({ ...valid, ...bad }, valid.name));
  }
  assert.equal(validate({ ...valid, name_matches: false, blockers: ["no_name_match"] }, valid.name).name_matches, false);
});
