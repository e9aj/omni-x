import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./guardian-selected-report.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { selectedGuardianReport: report, selectedGuardianReportStillCurrent: current } = module.exports;
const assessmentId = "12345678-1234-4234-8234-123456789abc";
const findingId = "12345678-1234-4234-8234-123456789def";
const otherId = "22345678-1234-4234-8234-123456789def";
const finding = {
  id: findingId, assessment_id: assessmentId, severity: "high", state: "triaged",
  title: "Example title", target: "workspace://current", summary: "Example summary",
  recommendation: "Example guidance", source: "private source",
  remediation: { owner: "Team", due_date: "2026-12-31", plan: "Example plan", verification_note: "private evidence" },
  latest_retest: { observation: "private retest" },
};
const assessment = { id: assessmentId, updated: 123, title: "private assessment", targets: ["private target"], findings: [finding, { ...finding, id: otherId, title: "other finding" }] };
const minimal = report(assessment, [findingId], []);
assert.match(minimal.text, /Severity: high/);
assert.doesNotMatch(minimal.text, /Example|private|workspace|other finding/);
const full = report(assessment, [findingId], ["title", "guidance", "target", "plan"]);
for (const value of ["Example title", "Example summary", "Example guidance", "workspace://current", "Example plan", "2026-12-31"]) assert.ok(full.text.includes(value));
assert.doesNotMatch(full.text, /private|other finding/);
assert.equal(current(full, assessment), true);
assert.equal(current(full, { ...assessment, updated: 124 }), false);
assert.equal(current(full, { ...assessment, findings: [{ ...finding, summary: "changed" }] }), false);
assert.equal(current(full, { ...assessment, findings: [] }), false);
assert.equal(current(minimal, { ...assessment, findings: [{ ...finding, summary: "changed" }] }), true);
const hostile = report({ ...assessment, findings: [{ ...finding, summary: "password=synthetic-value\nContact test@example.org\n~~~\n<script>alert(1)</script>" }] }, [findingId], ["guidance"]);
assert.doesNotMatch(hostile.text, /synthetic-value|test@example\.org/);
assert.match(hostile.text, /~~~~text/);
for (const bad of [
  { ...finding, assessment_id: otherId }, { ...finding, severity: "high<script>" },
  { ...finding, state: "unknown" }, { ...finding, summary: "x".repeat(2001) },
]) assert.throws(() => report({ ...assessment, findings: [bad] }, [findingId], ["guidance"]));
assert.throws(() => report({ ...assessment, findings: [finding, finding] }, [findingId], []));
assert.throws(() => report(assessment, [], []));
assert.throws(() => report(assessment, [findingId, findingId], []));
assert.throws(() => report(assessment, [findingId], ["unexpected"]));
assert.throws(() => report({ ...assessment, findings: [{ ...finding, title: "~".repeat(65) }] }, [findingId], ["title"]));
const retest = { outcome: "inconclusive", provenance: "owner_attested_unverified", after_plan_approval: false,
  recorded_at: 1700000010, plan_updated: 1700000000, observation: "private observation", reference: "private reference", method: "private method" };
const risk = { review_due_date: "2026-12-31", accepted_at: 1700000000, reviewed_at: 1700000010, review_count: 2, rationale: "private rationale" };
const decided = { ...assessment, findings: [{ ...finding, state: "accepted", latest_retest: retest, risk_acceptance: risk }] };
const decisionReport = report(decided, [findingId], ["decisions"]);
assert.match(decisionReport.text, /Outcome: inconclusive/);
assert.match(decisionReport.text, /Recorded after a plan approval: no/);
assert.match(decisionReport.text, /Review due: 2026-12-31/);
assert.match(decisionReport.text, /Recorded subsequent reviews: 2/);
assert.doesNotMatch(decisionReport.text, /private|observation|reference|rationale/);
assert.doesNotMatch(report(decided, [findingId], []).text, /inconclusive|2026-12-31/);
assert.equal(current(decisionReport, decided), true);
assert.equal(current(decisionReport, { ...decided, findings: [{ ...decided.findings[0], latest_retest: { ...retest, outcome: "fail" } }] }), false);
for (const patch of [{ outcome: "pass\n# injected" }, { outcome: ["pass"] }, { provenance: "verified" },
  { after_plan_approval: "yes" }, { recorded_at: Infinity }, { plan_updated: -1 }]) {
  assert.throws(() => report({ ...decided, findings: [{ ...decided.findings[0], latest_retest: { ...retest, ...patch } }] }, [findingId], ["decisions"]));
}
for (const patch of [{ review_due_date: "2026-02-31" }, { review_count: -1 }, { reviewed_at: NaN }]) {
  assert.throws(() => report({ ...decided, findings: [{ ...decided.findings[0], risk_acceptance: { ...risk, ...patch } }] }, [findingId], ["decisions"]));
}
assert.throws(() => report({ ...decided, findings: [{ ...decided.findings[0], state: "open" }] }, [findingId], ["decisions"]));
console.log("Selected Guardian report checks passed");

const { saveSelectedGuardianReport: saveReport } = module.exports;
let written = [];
const save = async (text) => { written.push(text); return true; };
assert.equal(await saveReport(full, async () => assessment, save, () => true), true);
assert.deepEqual(written, [full.text]);
await assert.rejects(saveReport(full, async () => ({ ...assessment, updated: 124 }), save, () => true));
await assert.rejects(saveReport(full, async () => assessment, save, () => false));
assert.equal(written.length, 1);
assert.equal(await saveReport(full, async () => assessment, async () => false, () => true), false);
await assert.rejects(saveReport(full, async () => assessment, async () => { throw new Error("save failed"); }, () => true));
