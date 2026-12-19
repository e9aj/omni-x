import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./security-saved-sarif.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { savedAssessmentSarif: exportSarif } = module.exports;
const id = "12345678-1234-4234-8234-123456789abc";
const finding = "12345678-1234-4234-8234-123456789def";
const input = { id, title: "private title", targets: ["private target"], findings: [{
  id: finding, assessment_id: id, severity: "high", state: "triaged",
  title: "private title", summary: "private evidence", source: "private source", target: "private target",
  recommendation: "private recommendation", credentials: "synthetic secret",
}] };
const result = exportSarif(input);
const sarif = JSON.parse(result.text);
assert.equal(sarif.version, "2.1.0");
assert.equal(sarif.runs[0].results[0].guid, finding);
assert.equal(sarif.runs[0].results[0].level, "error");
assert.equal(sarif.runs[0].results[0].properties.state, "triaged");
assert.equal(result.text.includes("private"), false);
assert.equal(result.text.includes("synthetic secret"), false);
for (const changed of [{ id: "bad" }, { severity: "critical<script>" }, { state: "unknown" }, { assessment_id: finding }]) {
  assert.throws(() => exportSarif({ ...input, findings: [{ ...input.findings[0], ...changed }] }));
}
assert.throws(() => exportSarif({ ...input, findings: [input.findings[0], input.findings[0]] }));
assert.throws(() => exportSarif({ ...input, findings: Array(201).fill(input.findings[0]) }), /200/);
assert.equal(JSON.parse(exportSarif({ id, findings: [] }).text).runs[0].results.length, 0);
console.log("saved assessment SARIF checks passed");
