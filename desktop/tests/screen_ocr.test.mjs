import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-ocr.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { requireScreenOcrResult, applyScreenOcrReview } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('empty or unchanged OCR retains edited review and its saved-note link', () => {
  const current = 'Owner corrected OCR';
  const savedPath = 'screens/review.md';
  assert.deepEqual(applyScreenOcrReview(current, savedPath, { text: '', characters: 0, truncated: false }),
    { text: current, savedPath, outcome: 'empty' });
  assert.deepEqual(applyScreenOcrReview(current, savedPath, { text: ' \n ', characters: 3, truncated: false }),
    { text: current, savedPath, outcome: 'empty' });
  assert.deepEqual(applyScreenOcrReview(current, savedPath, { text: current, characters: current.length, truncated: false }),
    { text: current, savedPath, outcome: 'unchanged' });
  assert.deepEqual(applyScreenOcrReview(current, savedPath, { text: 'New visible text', characters: 16, truncated: false }),
    { text: 'New visible text', savedPath: '', outcome: 'replaced' });
});

test('accepts bounded OCR text, including an empty successful result', () => {
  assert.deepEqual(requireScreenOcrResult({ text: 'Visible label', characters: 13, truncated: false }),
    { text: 'Visible label', characters: 13, truncated: false });
  assert.deepEqual(requireScreenOcrResult({ text: '', characters: 0, truncated: false }),
    { text: '', characters: 0, truncated: false });
  assert.deepEqual(requireScreenOcrResult({ text: '😀', characters: 1, truncated: false }),
    { text: '😀', characters: 1, truncated: false });
  assert.equal(requireScreenOcrResult({ text: 'x'.repeat(20_000), characters: 20_001, truncated: true }).truncated, true);
});

test('shortens valid Unicode OCR on code-point boundaries for the review editor', () => {
  const source = '😀'.repeat(15_000);
  const review = requireScreenOcrResult({ text: source, characters: 15_000, truncated: false });
  assert.equal(review.text, '😀'.repeat(10_000));
  assert.equal(review.text.length, 20_000);
  assert.equal(review.characters, 15_000);
  assert.equal(review.truncated, true);
  const backendClipped = requireScreenOcrResult({ text: '😀'.repeat(20_000), characters: 21_000, truncated: true });
  assert.equal(backendClipped.text, '😀'.repeat(10_000));
  assert.equal(backendClipped.truncated, true);
});

test('rejects malformed OCR results before reviewed text can be replaced', () => {
  for (const value of [null, [], { text: 'x' }, { text: 'x'.repeat(20_001), characters: 20_001, truncated: true },
    { text: 'x', characters: -1, truncated: false }, { text: 'x', characters: 1.5, truncated: false },
    { text: 'x', characters: 1, truncated: 'false' },
    { text: 'x', characters: 2, truncated: false },
    { text: 'x', characters: 1, truncated: true },
    { text: 'x'.repeat(19_999), characters: 20_001, truncated: true },
    { text: 'x', characters: 1, truncated: false, source: 'injected' }]) {
    assert.throws(() => requireScreenOcrResult(value), /invalid response/);
  }
});
