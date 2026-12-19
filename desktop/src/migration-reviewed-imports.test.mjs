import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-batch.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { reviewedMigrationImports } = module.exports;

const sourceHash = "a".repeat(64);
const selected = [{ id: "conversation@200", title: "Synthetic review", preview: "Safe text",
  message_count: 2, preview_truncated: false, import_truncated: false, source_sha256: sourceHash }];
const planned = [{ conversation_id: selected[0].id, title: selected[0].title,
  message_count: 2, destination: "imports/conversation-201.md" }];
const receipts = [{ conversation_id: selected[0].id, source_sha256: sourceHash,
  message_count: 2, import_truncated: false, content_sha256: "b".repeat(64) }];
assert.deepEqual(reviewedMigrationImports(planned, selected, receipts, sourceHash), [{
  conversation_id: selected[0].id, destination: planned[0].destination, reviewed_sha256: receipts[0].content_sha256,
}]);
assert.throws(() => reviewedMigrationImports(planned, selected, [], sourceHash), /Review every selected/);
assert.throws(() => reviewedMigrationImports(planned, selected, [{ ...receipts[0], source_sha256: "c".repeat(64) }], sourceHash), /Review every selected/);
assert.throws(() => reviewedMigrationImports(planned, selected, [{ ...receipts[0], content_sha256: "invalid" }], sourceHash), /Review every selected/);
assert.throws(() => reviewedMigrationImports([{ ...planned[0], message_count: 3 }], selected, receipts, sourceHash), /no longer matches/);
console.log("migration reviewed-import binding checks passed");
