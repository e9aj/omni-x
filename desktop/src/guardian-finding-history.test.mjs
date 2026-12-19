import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./guardian-finding-history.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseFindingHistory } = module.exports;
const page = { assessment_id: "assessment", finding_id: "finding", updated: 42, finding_created: 1,
  provenance: "saved_decisions_not_independent_verification", next_before: null,
  events: [{ id: 4, kind: "finding_state_changed", created: 3, state: "triaged" },
    { id: 1, kind: "finding_recorded", created: 1 }] };
assert.deepEqual(parseFindingHistory(page, "assessment", "finding", 42, null), page);
for (const changed of [
  { updated: 43 }, { finding_id: "other" }, { next_before: 4 },
  { events: [{ id: 4, kind: "finding_recorded", created: 3, state: "private text" }] },
  { events: [{ id: 4, kind: "finding_state_changed", created: 3, state: "unknown" }] },
  { events: [{ id: 4, kind: "finding_risk_accepted", created: 3, review_due_date: "2030-02-31" }] },
  { events: [page.events[0], page.events[0]] },
]) assert.throws(() => parseFindingHistory({ ...page, ...changed }, "assessment", "finding", 42, null));
assert.throws(() => parseFindingHistory(page, "assessment", "finding", 42, 4));
console.log("Guardian finding history checks passed");
