import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";
if (!globalThis.crypto) globalThis.crypto = webcrypto;
function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, name => {
    if (!(name in deps)) throw new Error("Unexpected dependency");
    return deps[name];
  });
  return module.exports;
}
const batch = load("migration-batch"), source = load("migration-source-comparison");
const destinations = load("migration-destination-preflight");
const { inspectReceiptDifference } = load("migration-receipt-difference", {
  "./migration-batch": batch, "./migration-source-comparison": source,
  "./migration-destination-preflight": destinations,
});
const hash = "a".repeat(64), content = "Original synthetic note";
const plan = { source_sha256: hash, entries: [{ position: 201, path: "imports/note.md",
  content_sha256: await batch.noteDigest(content), message_count: 1, import_truncated: false }] };
const page = async offset => ({ source_sha256: hash, offset, next_offset: null,
  conversations: [{ id: "example@201", title: "Synthetic" }] });
const inspect = async (_path, id, sha) => ({ conversation_id: id, source_sha256: sha,
  content, message_count: 1, import_truncated: false });
const read = async path => ({ path, content: "Edited synthetic note" });
const run = (readNote = read, inspectNote = inspect, current = () => true) =>
  inspectReceiptDifference(plan, 201, "exports/original.json", hash, page, inspectNote, readNote, current);
assert.deepEqual(await run(), { expected: content, existing: "Edited synthetic note" });
await assert.rejects(run(async path => ({ path, content })), /now matches/);
await assert.rejects(run(async () => ({ path: "wrong.md", content })), /could not be checked/);
await assert.rejects(run(read, async (...args) => ({ ...await inspect(...args), content: "Changed" })), /original note changed/);
let current = true;
await assert.rejects(run(async path => { current = false; return read(path); }, inspect, () => current), /review changed/);
console.log("Migration receipt difference checks passed");
