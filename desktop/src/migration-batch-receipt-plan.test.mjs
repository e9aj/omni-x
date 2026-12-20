import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (!(key in deps)) throw new Error("Unexpected dependency"); return deps[key];
  });
  return module.exports;
}
const batch = load("migration-batch");
const destinations = load("migration-destination-preflight");
const source = load("migration-source-comparison");
const audit = load("migration-batch-audit", { "./migration-batch": batch, "./migration-destination-preflight": destinations });
const plans = load("migration-batch-receipt-plan", { "./migration-batch": batch,
  "./migration-batch-audit": audit, "./migration-destination-preflight": destinations, "./migration-source-comparison": source });
const hash = "a".repeat(64), content = "Private synthetic note";
const receipt = { path: "imports/example.md", conversation_id: "private-source-id@201", source_sha256: hash,
  content_sha256: await batch.noteDigest(content), message_count: 2, import_truncated: false };
const text = await plans.encodeMigrationBatchReceipt(hash, [receipt]);
assert.ok(!text.includes("private-source-id") && !text.includes(content) && !text.includes("original.json"));
const bytes = value => new TextEncoder().encode(value);
const plan = await plans.decodeMigrationBatchReceipt(bytes(text));
assert.equal(plan.entries[0].position, 201);
await assert.rejects(plans.decodeMigrationBatchReceipt(bytes(text.replace("example.md", "changed.md"))), /integrity/);
await assert.rejects(plans.decodeMigrationBatchReceipt(new Uint8Array(32_769)), /limit/);
await assert.rejects(plans.decodeMigrationBatchReceipt(new Uint8Array([0xff])), /UTF-8/);
await assert.rejects(plans.encodeMigrationBatchReceipt(hash, [{ ...receipt, path: "../escape.md" }]));
await assert.rejects(plans.encodeMigrationBatchReceipt(hash, [receipt, receipt]));
await assert.rejects(plans.encodeMigrationBatchReceipt(hash, [{ ...receipt, source_sha256: "b".repeat(64) }]));

const calls = [];
const readPage = async offset => {
  calls.push(["page", offset]);
  return { source_sha256: hash, offset, next_offset: null, conversations: [{ id: receipt.conversation_id, title: "Synthetic" }] };
};
const inspect = async (path, id, sha) => {
  calls.push(["inspect", id]);
  return { conversation_id: id, source_sha256: sha, message_count: 2, import_truncated: false, content };
};
const read = async path => { calls.push(["note", path]); return { path, content }; };
const run = (p = "exports/original.json", h = hash, page = readPage, current = () => true) =>
  plans.auditRestoredMigrationBatch(plan, p, h, page, inspect, read, current);
assert.deepEqual(await run(), [{ path: receipt.path, state: "exact" }]);
assert.deepEqual(calls.map(call => call[0]), ["page", "inspect", "note"]);
calls.length = 0;
await assert.rejects(run("../outside.json"));
await assert.rejects(run("exports/original.json", "b".repeat(64)));
await assert.rejects(run("exports/original.json", hash, readPage, () => false));
assert.deepEqual(calls, []);
await assert.rejects(run("exports/original.json", hash, async () => ({ source_sha256: "b".repeat(64), offset: 200, conversations: [] })));
await assert.rejects(run("exports/original.json", hash, async () => ({ source_sha256: hash, offset: 200, next_offset: null, conversations: [] })));
console.log("Portable batch receipt checks passed");
