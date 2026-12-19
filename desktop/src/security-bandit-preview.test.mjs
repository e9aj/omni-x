import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./security-bandit-preview.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireBanditPreview, requireBanditComparison } = module.exports;
const target = "workspace://current", sha256 = "a".repeat(64);
const preview = requireBanditPreview({
  execution: "read_only_report_parse_no_scanner_or_target_contact",
  preview: { target, sha256, results_seen: 2, findings_imported: 2, import_status: "available", provenance: "unverified_external_report_no_scanner_execution" },
}, target);
assert.equal(requireBanditPreview({ execution: "read_only_report_parse_no_scanner_or_target_contact",
  preview: { ...preview, import_status: "already_imported" } }, target).import_status, "already_imported");
for (const import_status of [undefined, ["available"], "unknown"]) {
  assert.throws(() => requireBanditPreview({ execution: "read_only_report_parse_no_scanner_or_target_contact",
    preview: { ...preview, import_status } }, target), /invalid/);
}
const comparison = { target, baseline_sha256: sha256, current_sha256: sha256, baseline_results_seen: 2,
  current_results_seen: 2, status: "unchanged", findings_changed: false, provenance: "unverified_external_report_read_only_comparison" };
const envelope = (data) => ({ execution: "read_only_saved_report_comparison_no_scanner_or_target_contact", comparison: data });
assert.deepEqual(requireBanditComparison(envelope(comparison), preview), comparison);
assert.equal(requireBanditComparison(envelope({ ...comparison, baseline_sha256: "b".repeat(64),
  status: "changed_requires_owner_review" }), preview).status, "changed_requires_owner_review");
for (const change of [{ target: "other" }, { current_sha256: "b".repeat(64) }, { current_results_seen: 3 },
  { findings_changed: true }, { baseline_results_seen: -1 }, { status: "changed_requires_owner_review" }, { extra: "untrusted" }]) {
  assert.throws(() => requireBanditComparison(envelope({ ...comparison, ...change }), preview), /invalid/);
}
console.log("Bandit report comparison checks passed");
