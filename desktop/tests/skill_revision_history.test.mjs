import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/skill-revision-history.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { requireSkillRevisionHistory, requireRetainedSkillVersion } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const sourceDigest = 'a'.repeat(64), revisionDigest = 'b'.repeat(64);
const entry = { id: 25, name: 'revision', source_name: 'original', source_sha256: sourceDigest, revision_sha256: revisionDigest, created: 1700000000 };

test('history is bound to the requested direct skill and bounded digest metadata', () => {
  assert.equal(requireSkillRevisionHistory({ name: 'original', before: null, entries: [entry], more: false, next_before: null }, 'original').entries.length, 1);
  assert.throws(() => requireSkillRevisionHistory({ name: 'other', before: null, entries: [entry], more: false, next_before: null }, 'other'));
  assert.throws(() => requireSkillRevisionHistory({ name: 'original', before: null, entries: [{ ...entry, source_sha256: 'bad' }], more: false, next_before: null }, 'original'));
  assert.throws(() => requireSkillRevisionHistory({ name: 'original', before: null, entries: Array(21).fill(entry), more: true, next_before: 25 }, 'original'));
});

test('only the exact retained instruction-only version can be staged', () => {
  const item = { name: 'original', sha256: sourceDigest, content: '---\nname: original\ndescription: Notes\n---\n\nRead notes.\n',
    manifest: { files: [{ path: 'SKILL.md', type: 'file' }] }, extra: 'ignored' };
  assert.deepEqual(requireRetainedSkillVersion(item, 'original', sourceDigest), { name: item.name, sha256: item.sha256, content: item.content });
  assert.throws(() => requireRetainedSkillVersion(item, 'original', revisionDigest));
  assert.throws(() => requireRetainedSkillVersion({ ...item, manifest: { files: [...item.manifest.files, { path: 'script.py', type: 'file' }] } }, 'original', sourceDigest));
});

test('page validation rejects stale cursors, duplicates and mismatched continuation', () => {
  const page = { name: 'original', before: 30, entries: [entry, { ...entry, id: 24 }], more: false, next_before: null };
  assert.equal(requireSkillRevisionHistory(page, 'original', 30).entries.length, 2);
  assert.throws(() => requireSkillRevisionHistory(page, 'original', 29));
  assert.throws(() => requireSkillRevisionHistory({ ...page, entries: [entry, entry] }, 'original', 30));
  assert.throws(() => requireSkillRevisionHistory({ ...page, entries: [{ ...entry, id: 30 }] }, 'original', 30));
  assert.throws(() => requireSkillRevisionHistory({ ...page, more: true, next_before: 24 }, 'original', 30));
  assert.throws(() => requireSkillRevisionHistory({ ...page, next_before: 24 }, 'original', 30));
});
