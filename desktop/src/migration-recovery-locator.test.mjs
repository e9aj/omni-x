import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-recovery-locator.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseLocatedConversation: parse } = module.exports;
const note = { source_sha256: "a".repeat(64), content_sha256: "b".repeat(64) };
const result = { ...note, status: "matched", conversation_id: "fixture@12" };
assert.deepEqual(parse(result, note, note.source_sha256), result);
for (const status of ["ambiguous", "not_found"]) {
  assert.equal(parse({ ...result, status, conversation_id: null }, note, note.source_sha256).status, status);
  assert.throws(() => parse({ ...result, status }, note, note.source_sha256));
}
for (const change of [{ source_sha256: "c".repeat(64) }, { content_sha256: "c".repeat(64) },
  { conversation_id: "fixture@01" }, { conversation_id: "bad\n@1" }, { status: "unknown" }, { content: "private" }]) {
  assert.throws(() => parse({ ...result, ...change }, note, note.source_sha256));
}
assert.throws(() => parse(result, note, "c".repeat(64)));
console.log("Migration recovery lookup checks passed");
