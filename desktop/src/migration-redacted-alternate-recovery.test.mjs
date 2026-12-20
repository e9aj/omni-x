import assert from "node:assert/strict";
import test from "node:test";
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
const batch = load("./migration-batch"), draft = load("./migration-redacted-draft");
const { recoverRedactedMigrationToNewDestination: recover } = load("./migration-redacted-alternate-recovery");
const sha = "a".repeat(64), id = "fixture@2", oldPath = "imports/old.md", newPath = "imports/new.md";
const source = { conversation_id: id, source_sha256: sha,
  content: "# Example\n\nImported from a user-selected ChatGPT export. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record.\n\n## User\n\n```text\nPrivate phrase and public text\n```\n\n---\nSource export: `\"fixture.json\"`\nSource SHA-256: `" + sha + "`\n" };
const expected = draft.previewRedactedMigrationDraft(source, ["Private phrase"]).note;
const note = { path: oldPath, conversation_id: "", source_sha256: sha, content_sha256: await batch.noteDigest(expected), redacted: true, redacted_position: 2 };
const existing = "Other local note", existingSha256 = await batch.noteDigest(existing);
function fixture() {
  const events = [];
  let written = false;
  const options = { note, existingSha256, sourcePath: "fixture.json", sourceSha256: sha, conversationId: id, phrases: ["Private phrase"], destination: newPath,
    isCurrent: () => true,
    inspect: async (_path, conversation_id, source_sha256) => ({ ...source, conversation_id, source_sha256 }),
    read: async (path) => {
      if (path === oldPath) return { path, content: existing };
      if (!written) throw new Error("Brain note not found");
      return { path, content: expected };
    },
    journal: (entry) => {
      events.push("journal");
      assert.equal(entry.redacted, true); assert.equal(entry.redacted_position, 2);
      assert.ok(!JSON.stringify(entry).includes("Private phrase") && !JSON.stringify(entry).includes("public text"));
    },
    create: async (path, content) => { events.push("create"); assert.equal(content, expected); written = true; return { path }; },
    settle: () => { events.push("settle"); },
  };
  return { options, events };
}
test("reconstructs exact redacted text, journals metadata, creates and verifies", async () => {
  const { options, events } = fixture();
  assert.equal(await recover(options), new TextEncoder().encode(expected).length);
  assert.deepEqual(events, ["journal", "create", "settle"]);
});
test("changed phrases, source, conflict, destination and cancellation cannot create", async () => {
  for (const change of ["phrases", "source", "conflict", "occupied", "same", "cancel"]) {
    const { options, events } = fixture();
    if (change === "phrases") options.phrases = ["public text"];
    if (change === "source") options.sourceSha256 = "b".repeat(64);
    if (change === "conflict") options.read = async (path) => ({ path, content: "changed" });
    if (change === "occupied") options.read = async (path) => ({ path, content: path === oldPath ? existing : "occupied" });
    if (change === "same") options.destination = oldPath.toUpperCase();
    if (change === "cancel") options.isCurrent = () => false;
    await assert.rejects(recover(options)); assert.deepEqual(events, []);
  }
});
test("uncertain create or readback retains the new journal", async () => {
  const { options, events } = fixture();
  options.create = async () => { events.push("create"); throw new Error("interrupted"); };
  await assert.rejects(recover(options));
  assert.deepEqual(events, ["journal", "create"]);
  const other = fixture();
  const read = other.options.read;
  other.options.read = async (path) => other.events.includes("create") ? { path, content: "unexpected" } : read(path);
  await assert.rejects(recover(other.options));
  assert.deepEqual(other.events, ["journal", "create"]);
});
