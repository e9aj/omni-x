import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./connection-compatibility.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseConnectionCompatibility: parse } = module.exports;
const review = { connection_id: "abc", credential_checked: false, remote_verified: false, approval_granted: false,
  operations: { discover: { state: "approval_required", reason: "local_prerequisites_met" },
    infer: { state: "blocked", reason: "discovery_only" }, delegate: { state: "unsupported", reason: "model_connection" } } };
assert.deepEqual(parse(review, "abc"), review);
for (const bad of [{ ...review, connection_id: "other" }, { ...review, remote_verified: true },
  { ...review, approval_granted: true }, { ...review, operations: { ...review.operations, infer: { state: "approval_required", reason: "discovery_only" } } },
  { ...review, operations: { ...review.operations, delegate: { state: "blocked", reason: "unknown" } } }]) {
  assert.throws(() => parse(bad, "abc"));
}
console.log("Connection compatibility checks passed");
