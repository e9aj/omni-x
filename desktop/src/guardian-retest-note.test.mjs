import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-retest-note.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { guardianRetestSnapshot: snapshot, guardianRetestNote: note, guardianRetestInsertion: insert } = module.exports;
const assessment = { id: "assessment", state: "active", targets: ["workspace://current"] };
const finding = { id: "finding", assessment_id: "assessment", state: "remediation_approved", updated: 20,
  title: "Synthetic finding", target: "workspace://current", summary: "Local fixture",
  remediation: { owner: "Team", due_date: null, plan: "Review input validation", verification_note: "",
    verification_current: true, updated: 10 } };
const sheet = { method: "Reviewed fixture validation", reference: "TEST-12", observation: "Rejected invalid fixture input", outcome: "pass" };
const original = snapshot(assessment, finding);
const draft = note(sheet, assessment, finding);
assert.match(draft, /Owner-attested retest: pass/);
assert.match(draft, /workspace:\/\/current/);
assert.equal(insert(original, assessment, finding, sheet, draft), draft);
for (const outcome of ["", "fail", "inconclusive"]) assert.throws(() => note({ ...sheet, outcome }, assessment, finding));
for (const reference of ["password=synthetic-value", "person@example.org", "bad\ntext", ""]) {
  assert.throws(() => note({ ...sheet, reference }, assessment, finding));
}
assert.throws(() => insert(original, assessment, { ...finding, updated: 21 }, sheet, draft));
assert.throws(() => insert(original, assessment, { ...finding, remediation: { ...finding.remediation, plan: "Changed" } }, sheet, draft));
assert.throws(() => insert(original, { ...assessment, targets: ["other"] }, finding, sheet, draft));
assert.throws(() => insert(original, assessment, finding, { ...sheet, observation: "Changed" }, draft));
assert.equal(snapshot(assessment, { ...finding, state: "triaged" }), null);
assert.equal(snapshot({ ...assessment, state: "closed" }, finding), null);
console.log("Guardian retest worksheet checks passed");
