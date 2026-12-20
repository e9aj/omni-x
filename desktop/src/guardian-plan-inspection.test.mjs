import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./guardian-plan-inspection.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requirePlanInspection } = module.exports;
const expected = { assessmentId: "assessment", findingId: "finding", updated: 42, eventId: 3, created: 12, due: null };
const value = { assessment_id: "assessment", finding_id: "finding", updated: 42, event_id: 3, created: 12,
  approval_event_id: 4, provenance: "saved_owner_plan_not_independently_verified", owner: "Fixture team",
  due_date: null, plan: "Review fixture input\nRecord findings", verification_note: "", due_change_reason: "" };
assert.deepEqual(requirePlanInspection(value, expected), value);
for (const patch of [{ updated: 43 }, { event_id: 4 }, { approval_event_id: 2 }, { due_date: "2030-01-01" },
  { provenance: "verified" }, { plan: "" }, { owner: "unsafe\nowner" }, { verification_note: "unsafe\u202etext" }]) {
  assert.throws(() => requirePlanInspection({ ...value, ...patch }, expected));
}
console.log("Guardian plan inspection checks passed");
