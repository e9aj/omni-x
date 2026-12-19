import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/guardian-finding-comparison.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseGuardianFindingSnapshot: parse, compareGuardianFindings: compare } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const finding = (assessment_id, id, extra = {}) => ({ assessment_id, id, title: 'Missing header', target: 'workspace://current', source: 'Manual review', severity: 'high', state: 'open', summary: 'private summary', recommendation: 'private note', ...extra });
const snapshot = (id, findings, updated = 1) => parse({ assessment: { id, updated, findings } }, { id, updated });

test('only comparison metadata is retained, and stale or mismatched records fail closed', () => {
  const first = finding('a', '1');
  assert.deepEqual(snapshot('a', [first]).findings[0], { id: '1', title: 'Missing header', target: 'workspace://current', source: 'Manual review', severity: 'high', state: 'open' });
  assert.throws(() => parse({ assessment: { id: 'a', updated: 2, findings: [] } }, { id: 'a', updated: 1 }), /changed/);
  assert.throws(() => snapshot('a', [finding('b', '1')]), /metadata/);
  assert.throws(() => snapshot('a', [first, first]), /metadata/);
  assert.throws(() => snapshot('a', [finding('a', '1', { state: 'verified' })]), /metadata/);
  assert.throws(() => snapshot('a', [finding('a', '1', { title: 'bad\u202etext' })]), /metadata/);
});

test('compares exact metadata, with missing and changed records kept distinct', () => {
  const before = snapshot('a', [finding('a', '1'), finding('a', '2', { title: 'Old' }), finding('a', '3', { title: 'Same' })]);
  const after = snapshot('b', [finding('b', '4', { state: 'fixed' }), finding('b', '5', { title: 'New' }), finding('b', '6', { title: 'Same' })]);
  const rows = compare(before, after);
  assert.deepEqual(Object.fromEntries(rows.map((row) => [row.title, row.kind])), { 'Missing header': 'changed', New: 'only_current', Old: 'only_selected', Same: 'same' });
  assert.throws(() => compare(before, before), /different/);
});

test('duplicates are ambiguous and differing source or target is never paired', () => {
  const before = snapshot('a', [finding('a', '1'), finding('a', '2'), finding('a', '3', { source: 'Other' })]);
  const after = snapshot('b', [finding('b', '4'), finding('b', '5', { target: 'workspace://other' })]);
  const rows = compare(before, after);
  assert.equal(rows.find((row) => row.kind === 'ambiguous').selected.length, 2);
  assert.equal(rows.filter((row) => row.kind === 'only_selected').length, 1);
  assert.equal(rows.filter((row) => row.kind === 'only_current').length, 1);
});
