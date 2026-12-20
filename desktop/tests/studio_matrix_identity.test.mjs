import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/studio-matrix-identity.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { renameStudioMatrixOption, renameStudioMatrixCriterion } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const matrix = { title: 'Decision', options: ['A', 'B'], criteria: [
  { label: 'Cost', weight: 4, scores: [0, 5], note: 'A is cheaper' },
  { label: 'Time', weight: 2, scores: [3, 4], note: 'Estimate' },
] };

test('option changes clear only that score column and all potentially stale notes', () => {
  const result = renameStudioMatrixOption(matrix, 0, 'C');
  assert.equal(result.affected, 4);
  assert.deepEqual(result.next.criteria.map(x => x.scores), [[null, 5], [null, 4]]);
  assert.deepEqual(result.next.criteria.map(x => x.note), ['', '']);
  assert.deepEqual(result.next.criteria.map(x => x.weight), [4, 2]);
  assert.deepEqual(matrix.criteria[0].scores, [0, 5]);
});

test('criterion changes reset only its evidence, including weight', () => {
  const result = renameStudioMatrixCriterion(matrix, 0, 'Risk');
  assert.equal(result.affected, 4);
  assert.deepEqual(result.next.criteria[0], { label: 'Risk', weight: 1, scores: [null, null], note: '' });
  assert.deepEqual(result.next.criteria[1], matrix.criteria[1]);
});

test('formatting-only edits retain evidence and invalid indices fail closed', () => {
  assert.equal(renameStudioMatrixOption(matrix, 0, ' A ').affected, 0);
  assert.deepEqual(renameStudioMatrixCriterion(matrix, 0, ' Cost ').next.criteria[0].scores, [0, 5]);
  assert.throws(() => renameStudioMatrixOption(matrix, -1, 'C'));
  assert.throws(() => renameStudioMatrixCriterion(matrix, 10, 'Risk'));
});
