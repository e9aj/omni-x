import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-risk-inspection.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireRiskInspection } = module.exports;
const expected = { assessmentId: "assessment", findingId: "finding", updated: 42, eventId: 3,
  kind: "finding_risk_reviewed", created: 12, due: "2020-01-01" };
const value = { assessment_id: "assessment", finding_id: "finding", updated: 42, event_id: 3,
  kind: "finding_risk_reviewed", created: 12, review_due_date: "2020-01-01",
  provenance: "owner_attested_unverified", rationale: "Owner accepted the documented residual risk." };
assert.deepEqual(requireRiskInspection(value, expected), value);
for (const patch of [{ updated: 43 }, { event_id: 4 }, { kind: "finding_risk_accepted" },
  { review_due_date: "2020-02-31" }, { provenance: "verified" }, { rationale: "unsafe\u202etext" }]) {
  assert.throws(() => requireRiskInspection({ ...value, ...patch }, expected));
}
console.log("Guardian risk inspection checks passed");
