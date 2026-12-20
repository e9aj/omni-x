import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (key) => {
    if (!(key in dependencies)) throw new Error(`Unexpected dependency ${key}`);
    return dependencies[key];
  });
  return module.exports;
}
const batch = load("migration-batch");
const draft = load("migration-redacted-draft");
const { compareRedactedMigrationRecovery: compare } = load("migration-redacted-recovery", {
  "./migration-batch": batch, "./migration-redacted-draft": draft,
});
const { locateRedactedMigrationConversation: locate } = load("migration-redacted-recovery", {
  "./migration-batch": batch, "./migration-redacted-draft": draft,
});
const recovery = load("migration-recovery");
const hash = "a".repeat(64), id = "synthetic@2";
const source = { conversation_id: id, source_sha256: hash,
  content: "# Example\n\nImported from a user-selected ChatGPT export. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record.\n\n## User\n\n```text\nPrivate phrase and public text\n```\n\n---\nSource export: `\"fixture.json\"`\nSource SHA-256: `" + hash + "`\n" };
const preview = draft.previewRedactedMigrationDraft(source, ["Private phrase"]);
const note = { path: "Imports/redacted.md", conversation_id: "", source_sha256: hash,
  content_sha256: await batch.noteDigest(preview.note), redacted: true };
const existing = "Different synthetic note", existingHash = await batch.noteDigest(existing);
const inspect = async (path, selected, digest) => { assert.equal(path, "export.json"); assert.equal(selected, id); assert.equal(digest, hash); return source; };
const read = async (path) => ({ path, content: existing });
const args = [note, existingHash, "export.json", hash, id, ["Private phrase"], inspect, read];

test("re-entered phrases reconstruct only the exact reviewed redacted import", async () => {
  assert.deepEqual(await compare(...args), { expected: preview.note, existing, existingSha256: existingHash });
  await assert.rejects(compare(note, existingHash, "export.json", hash, id, ["public text"], inspect, read), /differs/);
  await assert.rejects(compare(note, existingHash, "export.json", hash, id, ["Private phrase"],
    async () => ({ ...source, source_sha256: "b".repeat(64) }), read), /original conversation/);
  await assert.rejects(compare(note, existingHash, "export.json", hash, id, ["Private phrase"], inspect,
    async (path) => ({ path, content: "changed" })), /existing note changed/);
});

test("changed or invalid reviews stop before reading the existing note", async () => {
  let current = true, reads = 0;
  await assert.rejects(compare(note, existingHash, "export.json", hash, id, ["Private phrase"],
    async () => { current = false; return source; }, async () => { reads++; }, () => current), /comparison changed/);
  await assert.rejects(compare(note, existingHash, "export.json", "b".repeat(64), id, ["Private phrase"], inspect,
    async () => { reads++; }), /exact original/);
  assert.equal(reads, 0);
});

test("position survives restart without source identifiers or redaction phrases", () => {
  let stored = null;
  const storage = { getItem: () => stored, setItem: (_, value) => { stored = value; }, removeItem: () => { stored = null; } };
  recovery.writeMigrationRecovery(storage, [{ ...note, conversation_id: id, redacted_position: 2 }]);
  assert.equal(JSON.parse(stored).version, 4);
  assert.doesNotMatch(stored, /synthetic@2|Private phrase/);
  const [restored] = recovery.readMigrationRecovery(storage);
  assert.equal(restored.redacted_position, 2);
  assert.equal(restored.conversation_id, "");
  assert.equal(recovery.migrationRecoveryMatches([restored], [{ ...note, redacted_position: 2 }]), true);
  assert.equal(recovery.migrationRecoveryMatches([restored], [note]), false);
  for (const value of [-1, 10_000, 1.5, NaN]) {
    assert.throws(() => recovery.writeMigrationRecovery(storage, [{ ...note, redacted_position: value }]));
  }
  assert.throws(() => recovery.writeMigrationRecovery(storage, [{ ...note, redacted: undefined, redacted_position: 2 }]));
});

test("locating reads one exact page and rejects ambiguous, stale or changed exports", async () => {
  const positioned = { ...note, redacted_position: 205 };
  let reads = 0;
  const page = async (path, offset) => {
    reads++; assert.equal(path, "export.json"); assert.equal(offset, 200);
    return { source_sha256: hash, offset, conversations: [{ id: "first@200" }, { id: "original@205" }] };
  };
  assert.equal(await locate(positioned, "export.json", hash, page), "original@205");
  await assert.rejects(locate(positioned, "export.json", "b".repeat(64), page));
  await assert.rejects(locate(positioned, "export.json", hash, page, () => false));
  assert.equal(reads, 1);
  await assert.rejects(locate(positioned, "export.json", hash, async () => ({ source_sha256: hash, offset: 200,
    conversations: [{ id: "first@205" }, { id: "second@205" }] })), /position/);
  await assert.rejects(locate(positioned, "export.json", hash, async () => ({ source_sha256: "b".repeat(64), offset: 200, conversations: [] })), /page changed/);
  await assert.rejects(compare({ ...note, redacted_position: 3 }, existingHash, "export.json", hash, id, ["Private phrase"], inspect, read), /exact original/);
});
