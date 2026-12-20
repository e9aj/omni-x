import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(new URL(`${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  cache.set(name, module.exports);
  new Function("module", "exports", "require", script)(module, module.exports, (dependency) => {
    assert.match(dependency, /^\.\/migration-[a-z-]+$/);
    return load(dependency);
  });
  cache.set(name, module.exports);
  return module.exports;
}
const { noteDigest } = load("./migration-batch");
const { recoverMigrationToNewDestination } = load("./migration-alternate-recovery");
const original = "Exact reviewed synthetic conversation";
const existing = "Different synthetic note";
const source = "a".repeat(64);
const note = { path: "imports/old.md", conversation_id: "", source_sha256: source, content_sha256: await noteDigest(original) };
const existingSha256 = await noteDigest(existing);
function fixture(overrides = {}) {
  const events = [];
  const options = {
    note, existingSha256, sourcePath: "exports/test.json", sourceSha256: source, conversationId: "test@0", destination: "imports/new.md",
    inspect: async (_path, id, sha) => { events.push("source"); return { conversation_id: id, source_sha256: sha, content: original }; },
    read: async (path) => {
      events.push(`read:${path}`);
      if (path === note.path) return { path, content: existing };
      if (!events.includes("create")) throw new Error("Brain note not found");
      return { path, content: original };
    },
    journal: (entry) => { events.push("journal"); assert.equal(entry.path, "imports/new.md"); assert.equal(entry.content_sha256, note.content_sha256); },
    create: async (path, id, sha, destination, digest) => {
      events.push("create"); assert.equal(path, "exports/test.json"); assert.equal(id, "test@0");
      assert.equal(sha, source); assert.equal(digest, note.content_sha256);
      return { path: destination, source_sha256: sha, size: original.length };
    },
    settle: (entry) => { events.push("settle"); assert.equal(entry.path, "imports/new.md"); }, ...overrides,
  };
  return { events, options };
}
{
  const { events, options } = fixture();
  assert.equal(await recoverMigrationToNewDestination(options), original.length);
  assert.deepEqual(events, ["source", "read:imports/old.md", "read:imports/new.md", "journal", "create", "read:imports/new.md", "settle"]);
}
for (const change of [
  { destination: "imports/OLD.md" }, { destination: "../escape.md" }, { note: { ...note, redacted: true } },
  { note: { ...note, excerpt: { position: 0, ranges: [{ start: 0, end: 1 }] } } },
  { sourceSha256: "b".repeat(64) }, { inspect: async () => ({ conversation_id: "test@0", source_sha256: source, content: "Changed" }) },
  { read: async (path) => ({ path, content: "Changed" }) }, { isCurrent: () => false },
]) {
  const { events, options } = fixture(change);
  await assert.rejects(recoverMigrationToNewDestination(options));
  assert.ok(!events.includes("journal") && !events.includes("create") && !events.includes("settle"));
}
{
  const { events, options } = fixture();
  options.journal = () => { throw new Error("storage unavailable"); };
  await assert.rejects(recoverMigrationToNewDestination(options), /storage unavailable/);
  assert.ok(!events.includes("create") && !events.includes("settle"));
}
{
  const { events, options } = fixture();
  const read = options.read;
  options.read = async (path) => path === options.destination ? { path, content: "Occupied" } : read(path);
  await assert.rejects(recoverMigrationToNewDestination(options), /already exists/);
  assert.ok(!events.includes("journal") && !events.includes("create"));
}
{
  const { events, options } = fixture();
  options.create = async () => { events.push("create"); throw new Error("interrupted"); };
  await assert.rejects(recoverMigrationToNewDestination(options), /interrupted/);
  assert.ok(events.includes("journal") && events.includes("create") && !events.includes("settle"));
}
{
  const { events, options } = fixture();
  const read = options.read;
  options.read = async (path) => events.includes("create") ? { path, content: "Unexpected" } : read(path);
  await assert.rejects(recoverMigrationToNewDestination(options), /differs/);
  assert.ok(events.includes("journal") && !events.includes("settle"));
}
console.log("Migration alternate recovery checks passed");
