import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';

async function load(name, dependencies = {}) {
  const source = await readFile(new URL(`./${name}.ts`, import.meta.url), 'utf8');
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function('require', 'module', 'exports', script)((key) => {
    if (!(key in dependencies)) throw new Error(`Unexpected import ${key}`);
    return dependencies[key];
  }, module, module.exports);
  return module.exports;
}
const batch = await load('migration-batch');
const draft = await load('migration-redacted-draft');
const recovery = await load('migration-recovery');
const { verifyRedactedMigrationImport: verify } = await load('migration-redacted-import', {
  './migration-batch': batch, './migration-redacted-draft': draft,
});
const hash = 'a'.repeat(64);
const source = { conversation_id: 'fixture@0', source_sha256: hash,
  content: '# Example\n\nImported from a user-selected ChatGPT export. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record.\n\n## User\n\n```text\nPrivate phrase and public text\n```\n\n---\nSource export: `"fixture.json"`\nSource SHA-256: `' + hash + '`\n' };
const preview = draft.previewRedactedMigrationDraft(source, ['Private phrase']);

test('redacted import binds the exact source and reviewed output before hashing', async () => {
  const result = await verify(preview, async (id, digest) => {
    assert.equal(id, source.conversation_id); assert.equal(digest, hash); return source;
  }, () => true);
  assert.equal(result.note, preview.note);
  assert.equal(result.sha256, await batch.noteDigest(preview.note));
  assert.doesNotMatch(result.note, /Private phrase/);
  await assert.rejects(verify({ ...preview, note: 'forged' }, async () => source, () => true), /changed/);
  await assert.rejects(verify(preview, async () => ({ ...source, content: source.content + 'changed' }), () => true), /changed/);
});

test('a stale review stops before a write can be authorised', async () => {
  let current = true;
  await assert.rejects(verify(preview, async () => { current = false; return source; }, () => current), /changed/);
  let inspected = false;
  await assert.rejects(verify(preview, async () => { inspected = true; return source; }, () => false), /changed/);
  assert.equal(inspected, false);
});

test('redacted recovery stores fingerprints only and verifies exact readback', async () => {
  let stored = null;
  const storage = { getItem: () => stored, setItem: (_, value) => { stored = value; }, removeItem: () => { stored = null; } };
  const pending = { path: 'Imports/redacted.md', conversation_id: source.conversation_id, source_sha256: hash,
    content_sha256: await batch.noteDigest(preview.note), redacted: true };
  recovery.writeMigrationRecovery(storage, [pending]);
  assert.equal(JSON.parse(stored).version, 3);
  assert.doesNotMatch(stored, /Private phrase|public text|fixture@0/);
  const [restored] = recovery.readMigrationRecovery(storage);
  assert.equal(restored.redacted, true);
  assert.equal(recovery.migrationRecoveryMatches([restored], [pending]), true);
  assert.equal(recovery.migrationRecoveryMatches([restored], [{ ...pending, redacted: undefined }]), false);
  assert.equal(await recovery.verifyUnconfirmedMigrationNote(restored, { path: pending.path, content: preview.note }), new TextEncoder().encode(preview.note).length);
  await assert.rejects(recovery.verifyUnconfirmedMigrationNote(restored, { path: pending.path, content: preview.note + 'changed' }), /differs/);
  assert.throws(() => recovery.writeMigrationRecovery(storage, [{ ...pending, excerpt: { position: 0, ranges: [{ start: 1, end: 2 }] } }]), /unreadable/);
});
