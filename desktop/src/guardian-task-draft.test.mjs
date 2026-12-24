import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./guardian-task-draft.ts", import.meta.url), "utf8");
const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", output)(module, module.exports);
const { guardianTaskDraft: draft } = module.exports;
const assessment = { id: "11111111-1111-1111-1111-111111111111", state: "active", updated: 1, title: "private assessment" };
const finding = { id: "22222222-2222-2222-2222-222222222222", assessment_id: assessment.id, state: "triaged", severity: "high", updated: 2,
  title: "private title", target: "private target", summary: "private evidence", recommendation: "private recommendation" };
const text = draft(assessment, finding);
assert.ok(text.includes(finding.id) && text.includes("Do not run tools"));
assert.ok(!text.includes("private"));
assert.throws(() => draft({ ...assessment, state: "closed" }, finding));
assert.throws(() => draft(assessment, { ...finding, state: "fixed" }));
assert.throws(() => draft(assessment, { ...finding, assessment_id: "other" }));
assert.throws(() => draft(assessment, { ...finding, severity: "injected" }));
assert.throws(() => draft(assessment, { ...finding, updated: NaN }));
const approved = { ...finding, state: "remediation_approved", updated: 20 };
const retest = { outcome: "fail", provenance: "owner_attested_unverified", plan_updated: 10,
  recorded_at: 15, after_plan_approval: true, method: "private method", reference: "private reference", observation: "private observation" };
const failedDraft = draft(assessment, { ...approved, latest_retest: retest });
assert.match(failedDraft, /failed owner-attested retest/);
assert.match(failedDraft, /Recorded after plan approval/);
assert.doesNotMatch(failedDraft, /private/);
assert.match(draft(assessment, { ...approved, latest_retest: { ...retest, outcome: "inconclusive" } }), /evidence missing/);
const historical = draft(assessment, { ...approved, latest_retest: { ...retest, after_plan_approval: false } });
assert.match(historical, /Recorded before the latest plan approval/);
assert.doesNotMatch(historical, /Review the failed/);
for (const patch of [{ provenance: "verified" }, { outcome: "unknown" }, { recorded_at: 21 },
  { recorded_at: 9 }, { plan_updated: NaN }, { after_plan_approval: undefined }]) {
  assert.throws(() => draft(assessment, { ...approved, latest_retest: { ...retest, ...patch } }));
}
console.log("Guardian task draft checks passed");
