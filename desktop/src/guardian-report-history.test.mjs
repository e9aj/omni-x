import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-report-history.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireReportHistory } = module.exports;
const receipt = { event_id: 1, created: 10, format: "bandit", sha256: "a".repeat(64),
  target: "workspace://current", results_seen: 3, findings_imported: 3, provenance: "unverified" };
const second = { ...receipt, event_id: 2, created: 20, sha256: "b".repeat(64), results_seen: 1, findings_imported: 1 };
const page = { assessment_id: "assessment", updated: 42, target: receipt.target, receipts: [second, receipt], next_before_id: null,
  comparison: null, provenance: "saved_unverified_receipts_no_finding_comparison" };
const check = (value, a = null, b = null) => requireReportHistory(value, "assessment", 42, receipt.target, a, b);
assert.deepEqual(check(page), page);
const compared = { ...page, comparison: { baseline_id: 1, current_id: 2, results_count_difference: -2,
  imported_count_difference: -2, same_digest: false, receipts: [receipt, second] } };
assert.deepEqual(check(compared, 1, 2), compared);
assert.deepEqual(check({ ...compared, receipts: [], next_before_id: null }, 1, 2).comparison.receipts, [receipt, second]);
for (const value of [{ ...page, updated: 43 }, { ...page, receipts: [receipt, receipt] },
  { ...page, receipts: [{ ...receipt, raw: "private" }] }, { ...page, receipts: [{ ...receipt, target: "other" }] },
  { ...page, receipts: [{ ...receipt, provenance: "verified" }] }]) assert.throws(() => check(value));
assert.throws(() => check({ ...compared, comparison: { ...compared.comparison, same_digest: true } }, 1, 2));
assert.throws(() => check({ ...compared, comparison: { ...compared.comparison, receipts: [receipt, { ...second, format: "sarif" }] } }, 1, 2));
assert.throws(() => check({ ...page, next_before_id: 5 }));
assert.throws(() => check({ ...page, receipts: [receipt, second] }));
assert.throws(() => check({ ...compared, comparison: { ...compared.comparison, receipts: [second, receipt] } }, 1, 2));
assert.throws(() => requireReportHistory({ ...page, next_before_id: 10 }, "assessment", 42, receipt.target, null, null, 5));
console.log("Guardian saved report history checks passed");
