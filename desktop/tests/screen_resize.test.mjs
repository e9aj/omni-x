import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-resize.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { screenResizeDimensions, screenResizeReviewMatches } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('local resize previews stay bounded and tied to their exact reviewed image', () => {
  assert.deepEqual(screenResizeDimensions(1600, 1000, 75), { width: 1200, height: 750 });
  assert.deepEqual(screenResizeDimensions(1600, 1000, 50), { width: 800, height: 500 });
  assert.deepEqual(screenResizeDimensions(1, 1, 50), { width: 1, height: 1 });
  for (const [width, height, percent] of [[2000, 2000, 50], [0, 100, 75], [1600, 1000, 100], [NaN, 1000, 50]]) {
    assert.throws(() => screenResizeDimensions(width, height, percent), /invalid/);
  }
  const review = { sourceRevision: 3, sourceUrl: 'blob:reviewed', sourceWidth: 1600, sourceHeight: 1000, percent: 75, width: 1200, height: 750 };
  assert.equal(screenResizeReviewMatches(review, 3, 'blob:reviewed', 1600, 1000), true);
  assert.equal(screenResizeReviewMatches(review, 4, 'blob:reviewed', 1600, 1000), false);
  assert.equal(screenResizeReviewMatches(review, 3, 'blob:replacement', 1600, 1000), false);
  assert.equal(screenResizeReviewMatches(review, 3, 'blob:reviewed', 1500, 1000), false);
  assert.equal(screenResizeReviewMatches({ ...review, width: 1201 }, 3, 'blob:reviewed', 1600, 1000), false);
});
