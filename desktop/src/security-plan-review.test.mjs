import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const source = readFileSync(new URL("./security-plan-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { securityPlanReviewSnapshot, securityPlanReviewMatches } = module.exports;
const assessment = { id: "synthetic-assessment", state: "active" };
const finding = {
  id: "synthetic-finding", assessment_id: assessment.id, state: "triaged", updated: 10,
  title: "Synthetic finding", severity: "medium", target: "workspace://fixture",
  summary: "Synthetic summary", recommendation: "Review configuration",
  remediation: { owner: "Fixture team", due_date: "2027-01-01", plan: "Review the local fixture", updated: 9 },
};
const snapshot = securityPlanReviewSnapshot(assessment, finding);
assert.ok(snapshot);
assert.equal(securityPlanReviewMatches(snapshot, assessment, finding), true);
for (const changes of [
  { updated: 11 }, { state: "remediation_approved" }, { assessment_id: "other" },
  { title: "Changed" }, { target: "workspace://other" }, { recommendation: "Changed" },
  { remediation: { ...finding.remediation, owner: "Other team" } },
  { remediation: { ...finding.remediation, due_date: null } },
  { remediation: { ...finding.remediation, plan: "Changed" } },
  { remediation: { ...finding.remediation, updated: 10 } },
]) assert.equal(securityPlanReviewMatches(snapshot, assessment, { ...finding, ...changes }), false);
for (const state of ["draft", "closed", "paused"]) {
  assert.equal(securityPlanReviewMatches(snapshot, { ...assessment, state }, finding), false);
}
assert.equal(securityPlanReviewSnapshot(assessment, { ...finding, remediation: null }), null);
assert.equal(securityPlanReviewSnapshot(assessment, { ...finding, updated: NaN }), null);
assert.equal(securityPlanReviewSnapshot(assessment, { ...finding, remediation: { ...finding.remediation, owner: " " } }), null);
assert.equal(securityPlanReviewSnapshot(assessment, { ...finding, remediation: { ...finding.remediation, plan: "" } }), null);
const server = await createServer({ server: { middlewareMode: true }, appType: "custom", optimizeDeps: { noDiscovery: true, include: [] } });
try {
  const { SecurityPlanReview } = await server.ssrLoadModule("/src/SecurityPlanReview.tsx");
  const render = (props) => renderToStaticMarkup(createElement(SecurityPlanReview, {
    assessment, finding, disabled: false, onConfirm() {}, ...props,
  }));
  assert.match(render({}), /Review saved remediation plan/);
  assert.doesNotMatch(render({}), /Approve reviewed plan/);
  assert.match(render({ disabled: true }), /<button[^>]*disabled=""[^>]*>Review saved remediation plan/);
  assert.match(render({ finding: { ...finding, remediation: null } }), /Save a remediation owner and plan/);
} finally {
  await server.close();
}
console.log("Guardian plan review checks passed");
