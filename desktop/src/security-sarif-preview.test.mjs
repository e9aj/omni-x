import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./security-sarif-preview.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseSecuritySarifPreview } = module.exports;
const target = "workspace://current";
const preview = { target, sha256: "a".repeat(64), results_seen: 2, findings_imported: 2,
  import_status: "available", provenance: "unverified_external_report_no_scanner_execution" };
const response = (data) => ({ execution: "read_only_report_parse_no_scanner_or_target_contact", preview: data });
assert.deepEqual(parseSecuritySarifPreview(response(preview), target), preview);
assert.equal(parseSecuritySarifPreview(response({ ...preview, import_status: "already_imported" }), target).import_status, "already_imported");
for (const import_status of [undefined, ["available"], "unknown"]) {
  assert.throws(() => parseSecuritySarifPreview(response({ ...preview, import_status }), target), /invalid/);
}
assert.throws(() => parseSecuritySarifPreview(response(preview), "other"), /invalid/);
console.log("SARIF report preflight checks passed");
