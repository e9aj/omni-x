import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./security-fix-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { securityFixReviewSnapshot, securityFixReviewMatches } = module.exports;
const assessment = { id: "assessment", state: "active" };
const finding = { id: "finding", assessment_id: "assessment", state: "remediation_approved", updated: 10,
  title: "Synthetic", severity: "medium", target: "workspace://current", summary: "Summary", recommendation: "Review",
  remediation: { owner: "Team", due_date: null, plan: "Plan", verification_note: "Local fixture passed", verification_current: true, approval_current: true, updated: 9 } };
const snapshot = securityFixReviewSnapshot(assessment, finding);
assert.ok(snapshot);
assert.equal(securityFixReviewMatches(snapshot, assessment, finding), true);
assert.equal(securityFixReviewMatches(snapshot, assessment, { ...finding, updated: 11 }), false);
assert.equal(securityFixReviewMatches(snapshot, assessment, { ...finding, remediation: { ...finding.remediation, verification_note: "Changed" } }), false);
assert.equal(securityFixReviewMatches(snapshot, { ...assessment, state: "closed" }, finding), false);
assert.equal(securityFixReviewSnapshot(assessment, { ...finding, assessment_id: "other" }), null);
assert.equal(securityFixReviewSnapshot(assessment, { ...finding, remediation: { ...finding.remediation, verification_current: false } }), null);
assert.equal(securityFixReviewSnapshot(assessment, { ...finding, state: "triaged" }), null);
for (const outcome of ["fail", "inconclusive"]) {
  assert.equal(securityFixReviewSnapshot(assessment, { ...finding, latest_retest: { outcome } }), null);
}
assert.ok(securityFixReviewSnapshot(assessment, { ...finding, latest_retest: { outcome: "pass", after_plan_approval: true } }));
assert.equal(securityFixReviewSnapshot(assessment, { ...finding, latest_retest: { outcome: "pass", after_plan_approval: false } }), null);
assert.equal(securityFixReviewSnapshot(assessment, { ...finding, remediation: { ...finding.remediation, approval_current: false } }), null);
assert.equal(securityFixReviewSnapshot(assessment, { ...finding, latest_retest: { outcome: "pass" } }), null);
console.log("Guardian fix review checks passed");
