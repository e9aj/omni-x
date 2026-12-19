import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[path];
  });
  return module.exports;
}
const batch = load("migration-batch");
const destinations = load("migration-destination-preflight");
const { checkMigrationImport: check, migrationPreflightTargets: targetsFor } = load("migration-import-preflight", {
  "./migration-batch": batch, "./migration-destination-preflight": destinations,
});
const source = "a".repeat(64), content = "Reviewed source";
const hash = await batch.noteDigest(content);
const item = { id: "fixture@0", title: "Fixture", preview: "", message_count: 1, preview_truncated: false,
  import_truncated: false, source_sha256: source };
const receipt = { conversation_id: item.id, source_sha256: source, message_count: 1, import_truncated: false, content_sha256: hash };
const plan = [{ conversation_id: item.id, title: item.title, message_count: 1, destination: "imports/fixture.md" }];
const targets = targetsFor(plan, [item], [receipt], source);
assert.equal(targets.length, 1);
assert.deepEqual(targetsFor(plan, [item], [{ ...receipt, source_sha256: "b".repeat(64) }], source), []);
const inspect = async (path, id, sha) => {
  assert.equal(path, "exports/conversations.json"); assert.equal(id, item.id); assert.equal(sha, source);
  return { conversation_id: id, source_sha256: sha, content, message_count: 1, import_truncated: false };
};
const missing = async () => { throw new Error("Brain note not found"); };
const run = (read, inspectSource = inspect, current = () => true) => check("exports/conversations.json", source, targets, inspectSource, read, current);
assert.deepEqual(await run(missing), [{ destination: "imports/fixture.md", state: "missing" }]);
assert.equal((await run(async () => ({ path: "imports/fixture.md" })))[0].state, "exists");
assert.equal((await run(async () => { throw new Error("offline"); }))[0].state, "unknown");
let reads = 0;
await assert.rejects(run(async () => { reads++; }, async (...args) => ({ ...await inspect(...args), content: "Changed" })), /source no longer/);
assert.equal(reads, 0);
await assert.rejects(run(missing, inspect, () => false), /selection changed/);
await assert.rejects(check("exports/conversations.json", source, [{ ...targets[0], destination: "../outside.md" }], inspect, missing), /valid/);
await assert.rejects(check("exports/conversations.json", source, [...targets, ...targets], inspect, missing), /invalid/);
console.log("Migration import preflight checks passed");
