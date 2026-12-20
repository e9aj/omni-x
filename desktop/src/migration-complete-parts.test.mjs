import { strict as assert } from "node:assert";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
const source = readFileSync(new URL("./migration-complete-parts.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { checkedCompleteMigrationPart: check } = module.exports;
const content = "Synthetic 😀 note";
const bytes = Buffer.from(content);
const part = { conversation_id: "fixture@0", source_sha256: "a".repeat(64), part: 0, total_parts: 2,
  title: "Conversation 1 - part 1 of 2", content, note_sha256: createHash("sha256").update(bytes).digest("hex"), note_bytes: bytes.length };
assert.deepEqual(await check(part, "fixture@0", part.source_sha256, 0), part);
for (const change of [{ content: "Changed" }, { note_bytes: 1 }, { note_sha256: "0".repeat(64) },
  { total_parts: 0 }, { total_parts: 41 }, { part: 1 }, { conversation_id: "other@0" }, { source_sha256: "b".repeat(64) }]) {
  await assert.rejects(check({ ...part, ...change }, "fixture@0", part.source_sha256, 0));
}
console.log("Complete migration part validation passed");
