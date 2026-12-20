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
const batch = load("migration-batch"), destinations = load("migration-destination-preflight");
const source = load("migration-source-comparison");
const audit = load("migration-batch-audit", { "./migration-batch": batch, "./migration-destination-preflight": destinations });
const plans = load("migration-batch-receipt-plan", { "./migration-batch": batch, "./migration-batch-audit": audit,
  "./migration-destination-preflight": destinations, "./migration-source-comparison": source });
const repair = load("migration-batch-repair", { "./migration-batch-receipt-plan": plans });
const hash = "a".repeat(64), content = "Synthetic reviewed note";
const entry = { path: "imports/review.md", position: 201, content_sha256: await batch.noteDigest(content),
  message_count: 2, import_truncated: false };
const plan = { source_sha256: hash, entries: [entry] };
const calls = [];
const page = async offset => {
  calls.push("page");
  return { source_sha256: hash, offset, next_offset: null, conversations: [{ id: "example@201", title: "Synthetic" }] };
};
const inspect = async (_path, id, sha) => {
  calls.push("source");
  return { conversation_id: id, source_sha256: sha, content, message_count: 2, import_truncated: false };
};
const missing = async path => { calls.push(path); throw "Brain note not found"; };
const run = (read = missing, current = () => true, inspectSource = inspect, position = 201, sourceHash = hash) =>
  repair.prepareMigrationBatchRepair(plan, position, "exports/original.json", sourceHash, page, inspectSource, read, current);
assert.deepEqual(await run(), { path: entry.path, offset: 200, conversationId: "example@201" });
assert.deepEqual(calls, ["page", "source", entry.path]);
calls.length = 0;
await assert.rejects(run(missing, () => true, inspect, 201, "b".repeat(64)));
await assert.rejects(run(missing, () => true, inspect, 202));
await assert.rejects(run(missing, () => false));
assert.deepEqual(calls, []);
await assert.rejects(run(async path => ({ path, content })));
await assert.rejects(run(async path => ({ path, content: "Changed" })));
await assert.rejects(run(async () => { throw "unavailable"; }));
calls.length = 0;
await assert.rejects(run(missing, () => true, async (_path, id, sha) =>
  ({ conversation_id: id, source_sha256: sha, content: "Changed", message_count: 2, import_truncated: false })));
assert.deepEqual(calls, ["page"]);
let current = true;
await assert.rejects(run(async () => { current = false; throw "Brain note not found"; }, () => current));
console.log("Migration receipt repair handoff checks passed");
