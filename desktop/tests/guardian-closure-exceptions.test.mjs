import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/guardian-closure-exceptions.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { guardianClosureExceptions: inspect } = await import(`data:text/javascript;base64,${Buffer.from(script).toString("base64")}`);
const findings = [
  { id: "open", assessment_id: "a", title: "Open", severity: "high", state: "open", remediation: { due_date: null } },
  { id: "due", assessment_id: "a", title: "Due", severity: "low", state: "accepted", risk_acceptance: { review_due_date: "2026-12-20" } },
  { id: "future", assessment_id: "a", title: "Future", severity: "low", state: "accepted", risk_acceptance: { review_due_date: "2027-01-01" } },
  { id: "fixed", assessment_id: "a", title: "Fixed", severity: "medium", state: "fixed" },
];
const assessment = { id: "a", updated: 1, state: "active", findings };
const review = { assessment_id: "a", updated: 1, state: "active", as_of_utc: "2026-12-20", provenance: "saved_assessor_records_not_independently_verified",
  total_findings: 4, unresolved_count: 1, critical_or_high_unresolved_count: 1, accepted_reviews_due_count: 1, fixed_count: 1 };
const worklist = { assessment_id: "a", as_of_utc: review.as_of_utc, provenance: review.provenance,
  unresolved_count: 1, critical_or_high_count: 1, accepted_reviews_due_count: 1,
  items: [{ finding_id: "open", severity: "high", state: "open", due_date: null }],
  accepted_reviews: [{ finding_id: "due", severity: "low", review_due_date: "2026-12-20" },
    { finding_id: "future", severity: "low", review_due_date: "2027-01-01" }] };

test("closure exceptions include unresolved and due risks only", () => {
  assert.deepEqual(inspect(assessment, review, worklist).map((row) => [row.id, row.reason]),
    [["open", "unresolved"], ["due", "risk_review_due"]]);
});

test("stale, incomplete, duplicate and mismatched snapshots fail closed", () => {
  assert.throws(() => inspect({ ...assessment, updated: 2 }, review, worklist));
  assert.throws(() => inspect(assessment, { ...review, accepted_reviews_due_count: 0 }, worklist));
  assert.throws(() => inspect(assessment, review, { ...worklist, accepted_reviews: worklist.accepted_reviews.slice(1) }));
  assert.throws(() => inspect(assessment, review, { ...worklist, items: [...worklist.items, ...worklist.items] }));
  assert.throws(() => inspect(assessment, review, { ...worklist, items: [{ ...worklist.items[0], due_date: "2026-12-21" }] }));
  assert.throws(() => inspect(assessment, review, { ...worklist, as_of_utc: "2026-12-21" }));
});
