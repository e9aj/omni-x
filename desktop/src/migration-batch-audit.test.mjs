import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";
if (!globalThis.crypto) globalThis.crypto = webcrypto;
function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (key) => {
    if (!(key in deps)) throw new Error("Unexpected dependency"); return deps[key];
  });
  return module.exports;
}
const batch = load("migration-batch");
const destination = load("migration-destination-preflight");
const { auditMigrationBatch: audit } = load("migration-batch-audit", {
  "./migration-batch": batch, "./migration-destination-preflight": destination,
});
const sourceHash = "a".repeat(64), content = "Reviewed content";
const receipt = { path: "imports/one.md", conversation_id: "fixture@0", source_sha256: sourceHash,
  content_sha256: await batch.noteDigest(content), message_count: 1, import_truncated: false };
const inspect = async (path, id, sha) => {
  assert.equal(path, "exports/original.json"); assert.equal(id, receipt.conversation_id); assert.equal(sha, sourceHash);
  return { conversation_id: id, source_sha256: sha, content, message_count: 1, import_truncated: false };
};
const read = async (path) => ({ path, content });
const run = (i = inspect, r = read, current = () => true) => audit("exports/original.json", sourceHash, [receipt], i, r, current);
assert.equal((await run())[0].state, "exact");
assert.equal((await run(inspect, async (path) => ({ path, content: "Edited" })))[0].state, "different");
assert.equal((await run(inspect, async () => { throw new Error("Brain note not found"); }))[0].state, "missing");
assert.equal((await run(inspect, async () => { throw new Error("unavailable"); }))[0].state, "note_unavailable");
assert.equal((await run(inspect, async () => ({ path: "other.md", content })))[0].state, "note_unavailable");
let reads = 0;
assert.equal((await run(async (...args) => ({ ...await inspect(...args), content: "Changed" }), async () => { reads++; }))[0].state, "source_unverified");
assert.equal((await run(async () => { throw new Error("source changed"); }, async () => { reads++; }))[0].state, "source_unverified");
assert.equal(reads, 0);
await assert.rejects(run(inspect, read, () => false), /changed/);
await assert.rejects(audit("exports/original.json", sourceHash, [receipt, receipt], inspect, read), /invalid/);
await assert.rejects(audit("exports/original.json", sourceHash, [{ ...receipt, path: "../outside.md" }], inspect, read));
await assert.rejects(audit("exports/original.json", "b".repeat(64), [receipt], inspect, read), /invalid/);
console.log("Migration batch audit checks passed");
