import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-reconsideration-inbox.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", compiled)(module, module.exports);
const parse = module.exports.requireReconsiderationPage;
const id = "12345678-1234-1234-1234-123456789abc";
const entry = { id, workforce_id: id, role: "Reviewer", source_revision: "a".repeat(64),
  evidence_sha256: "b".repeat(64), rejection_event_id: 3, signal: "repeated_failures" };
const page = { entries: [entry], older_cursor: null, scanned_count: 1 };
assert.deepEqual(parse(page), page);
for (const bad of [{ ...page, entries: [entry, entry], scanned_count: 2 },
  { ...page, entries: [{ ...entry, signal: "unknown" }] }, { ...page, older_cursor: "../bad" },
  { ...page, scanned_count: 0 }, { ...page, entries: [{ ...entry, evidence_sha256: "bad" }] }]) assert.throws(() => parse(bad));
console.log("workforce reconsideration inbox checks passed");
