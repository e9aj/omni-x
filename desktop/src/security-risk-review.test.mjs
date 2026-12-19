import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./security-risk-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { securityRiskReviewSnapshot: snapshot } = module.exports;
const assessment = { id: "assessment", state: "active", updated: 10 };
const finding = { id: "finding", assessment_id: "assessment", state: "triaged", updated: 11,
  title: "Synthetic finding", severity: "high", target: "workspace://current", summary: "Summary",
  recommendation: "Review", remediation: null, risk_acceptance: null };
const rationale = "Owner reviewed the residual risk and agreed the next review.";
const args = ["accept", rationale, "2026-12-31", "2026-12-19"];
const initial = snapshot(assessment, finding, ...args);
assert.ok(initial);
assert.notEqual(initial, snapshot(assessment, { ...finding, updated: 12 }, ...args));
assert.notEqual(initial, snapshot(assessment, { ...finding, summary: "Changed" }, ...args));
assert.notEqual(initial, snapshot({ ...assessment, updated: 12 }, finding, ...args));
assert.equal(snapshot({ ...assessment, state: "closed" }, finding, ...args), null);
assert.equal(snapshot(assessment, { ...finding, assessment_id: "other" }, ...args), null);
assert.equal(snapshot(assessment, finding, "renew", rationale, args[2], args[3]), null);
for (const due of ["2026-12-18", "2027-12-21", "2026-02-30", "not-a-date"]) {
  assert.equal(snapshot(assessment, finding, "accept", rationale, due, args[3]), null);
}
assert.equal(snapshot(assessment, finding, "accept", "short", args[2], args[3]), null);
const accepted = { ...finding, state: "accepted", risk_acceptance: {
  rationale, review_due_date: "2026-12-20", accepted_at: 10,
} };
const renewal = snapshot(assessment, accepted, "renew", rationale, args[2], args[3]);
assert.ok(renewal);
assert.notEqual(renewal, snapshot(assessment, { ...accepted, risk_acceptance: {
  ...accepted.risk_acceptance, review_due_date: "2026-12-21",
} }, "renew", rationale, args[2], args[3]));
console.log("Guardian risk review checks passed");
