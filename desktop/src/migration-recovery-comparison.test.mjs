import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, require = () => { throw new Error("Unexpected dependency"); }) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, require);
  return module.exports;
}
const batch = load("./migration-batch.ts");
const { compareMigrationRecovery: compare } = load("./migration-recovery-comparison.ts", (name) => {
  assert.equal(name, "./migration-batch");
  return batch;
});
const expected = "Original synthetic import";
const existing = "Different synthetic note";
const sourceHash = "a".repeat(64);
const note = { path: "imports/fixture.md", conversation_id: "", source_sha256: sourceHash, content_sha256: await batch.noteDigest(expected) };
const existingHash = await batch.noteDigest(existing);
let reads = 0;
const inspect = async (_path, id, sha) => ({ conversation_id: id, source_sha256: sha, content: expected });
const read = async (path) => { reads++; return { path, content: existing }; };
const args = [note, existingHash, "exports/fixture.json", sourceHash, "fixture@0", inspect, read];
assert.deepEqual(await compare(...args), { expected, existing, existingSha256: existingHash });
assert.equal(reads, 1);
await assert.rejects(compare(note, existingHash, "exports/fixture.json", "b".repeat(64), "fixture@0", inspect, read), /original export/);
await assert.rejects(compare(note, existingHash, "exports/fixture.json", sourceHash, "fixture@0",
  async () => ({ conversation_id: "fixture@0", source_sha256: sourceHash, content: "Wrong" }), read), /does not match/);
assert.equal(reads, 1);
await assert.rejects(compare(note, existingHash, "exports/fixture.json", sourceHash, "fixture@0", inspect,
  async (path) => ({ path, content: "Changed" })), /existing note changed/);
await assert.rejects(compare(...args, () => false), /comparison changed/);
let current = true;
await assert.rejects(compare(note, existingHash, "exports/fixture.json", sourceHash, "fixture@0", inspect,
  async (path) => { current = false; return { path, content: existing }; }, () => current), /comparison changed/);
console.log("Migration recovery comparison checks passed");
