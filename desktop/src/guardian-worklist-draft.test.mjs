import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", output)(module, module.exports, (id) => {
    if (!(id in dependencies)) throw new Error(`Unexpected import ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const single = load("./guardian-task-draft.ts");
const security = load("./security-types.ts");
const { guardianWorklistDraft: draft, guardianWorklistActionDraft: actionDraft } = load("./guardian-worklist-draft.ts", {
  "./guardian-task-draft": single, "./security-types": security,
});
const assessment = { id: "11111111-1111-1111-1111-111111111111", state: "active", updated: 10,
  authorization_expires: 200, targets: ["workspace://current"], findings: [] };
const finding = { id: "22222222-2222-2222-2222-222222222222", assessment_id: assessment.id, state: "triaged", severity: "high",
  target: "workspace://current", updated: 11, title: "private title", summary: "private evidence" };
const second = { ...finding, id: "33333333-3333-3333-3333-333333333333", state: "open" };
assessment.findings = [finding, second];
const result = draft(assessment, [second.id, finding.id], 100);
assert.ok(result.text.indexOf(second.id) < result.text.indexOf(finding.id));
assert.ok(result.text.includes("Do not run tools") && !result.text.includes("private") && !result.text.includes("workspace://"));
assert.notEqual(result.revision, draft({ ...assessment, updated: 12 }, [second.id, finding.id], 100).revision);
assert.notEqual(result.revision, draft({ ...assessment, findings: [{ ...finding, updated: 12 }, second] }, [second.id, finding.id], 100).revision);
assert.throws(() => draft(assessment, [finding.id, finding.id], 100));
assert.throws(() => draft(assessment, [], 100));
assert.throws(() => draft(assessment, Array(11).fill(finding.id), 100));
assert.throws(() => draft(assessment, [finding.id], 200));
assert.throws(() => draft({ ...assessment, state: "closed" }, [finding.id], 100));
assert.throws(() => draft({ ...assessment, findings: [{ ...finding, target: "outside" }] }, [finding.id], 100));
assert.throws(() => draft({ ...assessment, findings: [{ ...finding, state: "accepted" }] }, [finding.id], 100));
assert.throws(() => draft({ ...assessment, findings: [finding, finding] }, [finding.id], 100));
assert.throws(() => draft(assessment, ["missing"], 100));
const worklist = { assessment_id: assessment.id, as_of_utc: "2026-12-20",
  provenance: "saved_assessor_records_not_independently_verified", items: [
    { finding_id: finding.id, severity: "high", state: "triaged", due_date: null, timing: "unscheduled", next_action: "prepare_plan" },
    { finding_id: second.id, severity: "high", state: "open", due_date: null, timing: "unscheduled", next_action: "triage" },
  ] };
const action = actionDraft(assessment, worklist, [second.id, finding.id], 100);
assert.ok(action.text.includes("Review new finding") && action.text.includes("Prepare remediation plan"));
assert.ok(!action.text.includes("private") && !action.text.includes("workspace://"));
const changed = { ...worklist, items: [{ ...worklist.items[0], next_action: "approve_plan" }, worklist.items[1]] };
assert.notEqual(action.revision, actionDraft(assessment, changed, [second.id, finding.id], 100).revision);
for (const invalid of [
  { ...worklist, assessment_id: "other" },
  { ...worklist, provenance: "verified" },
  { ...worklist, as_of_utc: "2026-02-30" },
  { ...worklist, items: [worklist.items[0], worklist.items[0]] },
  { ...worklist, items: [{ ...worklist.items[0], severity: "low" }] },
  { ...worklist, items: [{ ...worklist.items[0], next_action: "triage" }] },
  { ...worklist, items: [{ ...worklist.items[0], due_date: "2026-12-21", timing: "upcoming" }] },
  { ...worklist, items: [{ ...worklist.items[0], timing: "overdue" }] },
]) assert.throws(() => actionDraft(assessment, invalid, [finding.id], 100));
const dated = { ...assessment, findings: [{ ...finding, remediation: { due_date: "2026-12-19" } }, second] };
const datedList = { ...worklist, items: [{ ...worklist.items[0], due_date: "2026-12-19", timing: "overdue" }, worklist.items[1]] };
assert.ok(actionDraft(dated, datedList, [finding.id], 100).text.includes("2026-12-19"));
console.log("Guardian worklist draft checks passed");
