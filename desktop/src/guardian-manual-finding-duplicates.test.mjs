import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-manual-finding-duplicates.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { matchingManualFindings } = module.exports;
const draft = { title: "Synthetic observation", severity: "low", target: "workspace://current", source: "Manual review",
  summary: "Synthetic summary", recommendation: "Review locally" };
const saved = { ...draft, id: "finding", state: "fixed" };
assert.deepEqual(matchingManualFindings([saved], { ...draft, title: `  ${draft.title} ` }), [saved]);
for (const key of Object.keys(draft)) {
  assert.deepEqual(matchingManualFindings([saved], { ...draft, [key]: "different" }), []);
}
assert.deepEqual(matchingManualFindings([saved], { ...draft, summary: " " }), []);
console.log("Guardian manual duplicate checks passed");
