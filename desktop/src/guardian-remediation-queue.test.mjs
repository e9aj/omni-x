import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-remediation-queue.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { guardianRemediationQueue, verifyRemediationQueueEntry } = module.exports;
const aid = "11111111-1111-4111-8111-111111111111";
const fid = "22222222-2222-4222-8222-222222222222";
const finding = { id: fid, assessment_id: aid, title: "Synthetic finding", severity: "high",
  state: "remediation_approved", updated: 20,
  remediation: { owner: "Fixture team", plan: "Fixture plan", due_date: null, verification_note: "Checked",
    verification_current: true, approval_current: true } };
const assessment = { id: aid, title: "Fixture", updated: 30, state: "active", findings: [finding] };
const now = Date.parse("2026-12-20T00:00:00Z") / 1000;
function action(f) { return guardianRemediationQueue([{ ...assessment, findings: [f] }], now)[0].action; }

test("routes superseded plans and non-passing retests before fix review", () => {
  assert.equal(action(finding), "review_fix");
  assert.equal(action({ ...finding, remediation: { ...finding.remediation, approval_current: false } }), "review_approval");
  assert.equal(action({ ...finding, remediation: { ...finding.remediation, approval_current: undefined } }), "review_approval");
  for (const outcome of ["fail", "inconclusive"]) {
    assert.equal(action({ ...finding, latest_retest: { outcome, after_plan_approval: true } }), "review_retest");
  }
  assert.equal(action({ ...finding, latest_retest: { outcome: "pass", after_plan_approval: false } }), "review_retest");
  assert.equal(action({ ...finding, latest_retest: { outcome: "pass", after_plan_approval: true },
    remediation: { ...finding.remediation, verification_current: false } }), "record_verification");
  assert.equal(action({ ...finding, latest_retest: { outcome: "pass", after_plan_approval: true } }), "review_fix");
});
test("rejects stale navigation when the approved plan is superseded", () => {
  const entry = guardianRemediationQueue([assessment], now)[0];
  assert.equal(verifyRemediationQueueEntry({ assessment }, entry, now), true);
  const changed = { ...assessment, findings: [{ ...finding, remediation: { ...finding.remediation, approval_current: false } }] };
  assert.equal(verifyRemediationQueueEntry({ assessment: changed }, entry, now), false);
});
