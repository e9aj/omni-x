import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const sourceCode = readFileSync(new URL("./migration-duplicate-check.ts", import.meta.url), "utf8");
const script = ts.transpileModule(sourceCode, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireMigrationDuplicateResult: requireResult } = module.exports;
const source = { conversation_id: "fixture@0", source_sha256: "a".repeat(64), content: "private text" };
const result = { conversation_id: source.conversation_id, source_sha256: source.source_sha256, folder: "imports",
  matches: ["imports/exact.md"], checked: 2, skipped: 0, complete: true, scope: "selected_folder_only_exact_note_content" };
assert.deepEqual(requireResult(result, source, "imports"), result);
for (const change of [
  { source_sha256: "b".repeat(64) }, { matches: ["other/exact.md"] }, { matches: ["imports/../exact.md"] },
  { matches: ["imports/exact.md", "imports/exact.md"] }, { checked: 201 }, { skipped: 1, complete: true },
]) assert.throws(() => requireResult({ ...result, ...change }, source, "imports"));
console.log("migration duplicate review checks passed");
