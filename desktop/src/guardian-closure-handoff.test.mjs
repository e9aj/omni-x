import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const modules = {};
function load(name) {
  if (modules[name]) return modules[name].exports;
  const code = ts.transpileModule(readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8"),
    { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} }; modules[name] = module;
  new Function("module", "exports", "require", code)(module, module.exports, path => load(path.replace("./", "")));
  return module.exports;
}
const { guardianClosureHandoff } = load("guardian-closure-handoff");
const id = "11111111-1111-4111-8111-111111111111";
const ids = [2, 3, 4].map(n => `${n}${n}${n}${n}${n}${n}${n}${n}-${n}${n}${n}${n}-4${n}${n}${n}-8${n}${n}${n}-${String(n).repeat(12)}`);
const now = Date.parse("2026-12-19T12:00:00Z") / 1000;
const findings = [
  { id: ids[0], assessment_id: id, title: "Private title", severity: "high", state: "open", target: "workspace://current", remediation: null },
  { id: ids[1], assessment_id: id, title: "Private risk", severity: "medium", state: "accepted", target: "workspace://current",
    risk_acceptance: { review_due_date: "2026-12-19", rationale: "Private rationale" } },
  { id: ids[2], assessment_id: id, title: "Private future", severity: "low", state: "accepted", target: "workspace://current",
    risk_acceptance: { review_due_date: "2027-01-01" } },
];
const assessment = { id, state: "active", updated: 20, authorization_expires: now + 100,
  targets: ["workspace://current"], findings };
const review = { assessment_id: id, state: "active", updated: 20, as_of_utc: "2026-12-19",
  snapshot_sha256: "a".repeat(64), total_findings: 3, unresolved_count: 1, critical_or_high_unresolved_count: 1,
  accepted_reviews_due_count: 1, fixed_count: 0, provenance: "saved_assessor_records_not_independently_verified" };
const worklist = { assessment_id: id, as_of_utc: review.as_of_utc, provenance: review.provenance,
  unresolved_count: 1, critical_or_high_count: 1, accepted_reviews_due_count: 1,
  items: [{ finding_id: ids[0], severity: "high", state: "open", due_date: null }],
  accepted_reviews: [{ finding_id: ids[1], severity: "medium", review_due_date: "2026-12-19" },
    { finding_id: ids[2], severity: "low", review_due_date: "2027-01-01" }] };
test("builds only explicitly selected closure metadata with no private text or execution", () => {
  const draft = guardianClosureHandoff(assessment, review, worklist, ids.slice(0, 2), now);
  assert.ok(draft.text.includes(ids[0]) && draft.text.includes(ids[1]));
  assert.ok(draft.text.includes("accepted-risk review due"));
  assert.doesNotMatch(draft.text, /Private|workspace:\/\/|2027-01-01/);
  assert.match(draft.text, /Do not execute tools/);
  assert.notEqual(draft.revision, guardianClosureHandoff(assessment, { ...review, snapshot_sha256: "b".repeat(64) }, worklist, ids.slice(0, 2), now).revision);
});
test("rejects stale, expired, out-of-scope or ineligible selections", () => {
  assert.throws(() => guardianClosureHandoff({ ...assessment, updated: 21 }, review, worklist, [ids[0]], now));
  assert.throws(() => guardianClosureHandoff(assessment, review, worklist, [ids[0]], now + 101));
  assert.throws(() => guardianClosureHandoff(assessment, review, worklist, [ids[2]], now));
  assert.throws(() => guardianClosureHandoff(assessment, review, worklist, [ids[0], ids[0]], now));
  assert.throws(() => guardianClosureHandoff({ ...assessment, targets: [] }, review, worklist, [ids[0]], now));
  assert.throws(() => guardianClosureHandoff(assessment, { ...review, snapshot_sha256: "bad" }, worklist, [ids[0]], now));
});
