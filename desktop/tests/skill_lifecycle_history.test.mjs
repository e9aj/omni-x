import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/skill-lifecycle-history.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { requireSkillLifecyclePage } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const entry = { id: 8, event: 'revision-rolled-back', created: 1700000000, source_name: 'parent', revision_name: 'child',
  source_sha256: 'a'.repeat(64), revision_sha256: 'b'.repeat(64), review_sha256: 'c'.repeat(64), lineage_event_id: 2, source_enabled: false };
const page = { name: 'parent', before: null, entries: [entry], more: false, next_before: null };

test('switch history is bound to skill, event, lineage and cursor', () => {
  assert.equal(requireSkillLifecyclePage(page, 'parent').entries[0].id, 8);
  assert.equal(requireSkillLifecyclePage({ ...page, name: 'child' }, 'child').entries.length, 1);
  assert.throws(() => requireSkillLifecyclePage({ ...page, name: 'other' }, 'other'));
  assert.throws(() => requireSkillLifecyclePage(page, 'parent', 8));
  for (const change of [{ lineage_event_id: 8 }, { review_sha256: 'bad' }, { source_enabled: undefined },
    { event: 'revision-activated' }, { revision_name: '../child' }]) {
    assert.throws(() => requireSkillLifecyclePage({ ...page, entries: [{ ...entry, ...change }] }, 'parent'));
  }
  assert.throws(() => requireSkillLifecyclePage({ ...page, entries: [entry, entry] }, 'parent'));
  assert.throws(() => requireSkillLifecyclePage({ ...page, more: true, next_before: 8 }, 'parent'));
});
