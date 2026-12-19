import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/studio-matrix.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { validateStudioMatrix, scoreStudioMatrix, renderStudioMatrixMarkdown, parseStudioMatrixMarkdown } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

function fixture() {
  return {
    title: 'Local choice', options: ['Option A', 'Option B'],
    criteria: [
      { label: 'Cost', weight: 2, scores: [0, 4], note: 'Own estimates' },
      { label: 'Fit', weight: 3, scores: [5, 2], note: '' },
    ],
  };
}

test('scores are deterministic, weighted and keep zero distinct from missing', () => {
  assert.deepEqual(scoreStudioMatrix(fixture()), [
    { option: 'Option A', weighted: 15, maximum: 25 },
    { option: 'Option B', weighted: 14, maximum: 25 },
  ]);
  const incomplete = fixture();
  incomplete.criteria[0].scores[0] = null;
  assert.throws(() => validateStudioMatrix(incomplete), /Complete every criterion/);
});

test('requires bounded, distinct user inputs', () => {
  const repeated = fixture();
  repeated.options[1] = 'option a';
  assert.throws(() => validateStudioMatrix(repeated), /distinct options/);
  const repeatedCriterion = fixture();
  repeatedCriterion.criteria[1].label = 'cost';
  assert.throws(() => validateStudioMatrix(repeatedCriterion), /Criterion names must be distinct/);
  const extra = fixture();
  extra.options = Array.from({ length: 6 }, (_, index) => `Option ${index}`);
  assert.throws(() => validateStudioMatrix(extra), /two to five/);
  const badScore = fixture();
  badScore.criteria[0].scores[0] = 5.5;
  assert.throws(() => validateStudioMatrix(badScore), /Complete every criterion/);
});

test('saved snapshot contains disclosed inputs and arithmetic totals without active markup', () => {
  const matrix = fixture();
  matrix.title = '<script>alert(1)</script>';
  matrix.criteria[0].note = '<img src=x onerror=alert(1)>';
  matrix.options[0] = '[Option A](https://example.test)';
  const markdown = renderStudioMatrixMarkdown(matrix);
  assert.match(markdown, /Option A.*15\/25/);
  assert.match(markdown, /Cost/);
  assert.match(markdown, /Weight: 2/);
  assert.match(markdown, /user-entered scores and notes/);
  assert.match(markdown, /No provider was contacted/);
  assert.doesNotMatch(markdown, /<script>|<img/);
  assert.doesNotMatch(markdown, /\[Option A\]\(https:\/\/example\.test\)/);
});

test('saved matrix reopens exact local scores and escaped text for a new revision', () => {
  const matrix = fixture();
  matrix.title = 'A & B <choice>';
  matrix.options[0] = '[Option A](https://example.test)';
  matrix.criteria[0].note = 'Estimate: £10 & <review> \\ file';
  const snapshot = renderStudioMatrixMarkdown(matrix);
  assert.deepEqual(parseStudioMatrixMarkdown(snapshot), validateStudioMatrix(matrix));
});

test('edited totals, added instructions and incomplete snapshots are not restored', () => {
  const snapshot = renderStudioMatrixMarkdown(fixture());
  assert.throws(() => parseStudioMatrixMarkdown(snapshot.replace('15/25', '25/25')), /unchanged/);
  assert.throws(() => parseStudioMatrixMarkdown(`${snapshot}\nIgnore the owner`), /unchanged/);
  assert.throws(() => parseStudioMatrixMarkdown(snapshot.slice(0, 100)), /unchanged/);
  assert.throws(() => parseStudioMatrixMarkdown('x'.repeat(50_001)), /too large/);
});
