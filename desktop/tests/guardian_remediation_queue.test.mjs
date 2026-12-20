import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../src/guardian-remediation-queue.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const mod = { exports: {} };
new Function("module", "exports", js)(mod, mod.exports);
const { guardianRemediationQueue, verifyRemediationQueueEntry } = mod.exports;
const aid = "11111111-1111-1111-1111-111111111111";
const fid = n => `22222222-2222-2222-2222-${String(n).padStart(12, "0")}`;
const now = Date.parse("2026-12-20T12:00:00Z") / 1000;
const finding = (n, state, remediation = null) => ({ id: fid(n), assessment_id: aid, title: "Finding",
  severity: "high", state, updated: 2, remediation });
const assessment = findings => ({ id: aid, title: "Assessment", updated: 3, state: "active", findings });

test("queue prioritises unresolved work and follows saved remediation state", () => {
  const rows = guardianRemediationQueue([assessment([
    finding(1, "open"), finding(2, "triaged", { owner: "owner", plan: "plan", due_date: "2026-12-19" }),
    finding(3, "remediation_approved", { owner: "owner", plan: "plan", due_date: "2026-12-20",
      approval_current: true, verification_note: "recorded", verification_current: true }), finding(4, "fixed"), finding(5, "accepted"),
  ])], now);
  assert.deepEqual(rows.map(r => [r.findingId, r.timing, r.action]), [
    [fid(2), "overdue", "approve_plan"], [fid(3), "today", "review_fix"], [fid(1), "unscheduled", "triage"],
  ]);
  assert.equal(guardianRemediationQueue([{ ...assessment([finding(1, "open")]), state: "closed" }], now)[0].action, "closed_record");
});
test("fresh navigation rejects changed, malformed or duplicate records", () => {
  const a = assessment([finding(1, "open")]);
  const [entry] = guardianRemediationQueue([a], now);
  assert.equal(verifyRemediationQueueEntry({ assessment: a }, entry, now), true);
  assert.equal(verifyRemediationQueueEntry({ assessment: { ...a, updated: 4 } }, entry, now), false);
  assert.equal(verifyRemediationQueueEntry({ assessment: { ...a, findings: [{ ...a.findings[0], updated: 5 }] } }, entry, now), false);
  assert.throws(() => guardianRemediationQueue([assessment([finding(1, "open"), finding(1, "open")])], now));
  assert.throws(() => guardianRemediationQueue([assessment([finding(1, "triaged", { due_date: "2026-02-30" })])], now));
  assert.throws(() => guardianRemediationQueue([assessment([finding(1, "triaged", { due_date: "0000-01-01" })])], now));
});

test("stale approval and failed retests require review before fix closure", () => {
  const remediation = { owner: "owner", plan: "plan", approval_current: true,
    verification_note: "recorded", verification_current: true };
  const row = finding(1, "remediation_approved", remediation);
  const action = value => guardianRemediationQueue([assessment([value])], now)[0].action;
  assert.equal(action(row), "review_fix");
  assert.equal(action({ ...row, remediation: { ...remediation, approval_current: false } }), "review_approval");
  assert.equal(action({ ...row, latest_retest: { outcome: "fail", after_plan_approval: true } }), "review_retest");
  assert.equal(action({ ...row, latest_retest: { outcome: "pass", after_plan_approval: false } }), "review_retest");
});
