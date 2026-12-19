import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-crop.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { screenCropPixels, screenCropReviewMatches, screenCropFromDrag, screenCropOverlay } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('maps an explicit crop to bounded image pixels', () => {
  assert.deepEqual(screenCropPixels(1000, 800, { left: 10, top: 25, width: 60, height: 50 }),
    { left: 100, top: 200, width: 600, height: 400 });
  assert.deepEqual(screenCropPixels(3, 3, { left: 50, top: 50, width: 50, height: 50 }),
    { left: 1, top: 1, width: 2, height: 2 });
});

test('rejects invalid, out-of-range, fractional and empty regions', () => {
  for (const crop of [
    { left: -1, top: 0, width: 50, height: 50 },
    { left: 60, top: 0, width: 50, height: 50 },
    { left: 0, top: 99, width: 50, height: 2 },
    { left: 0.5, top: 0, width: 50, height: 50 },
    { left: 0, top: 0, width: 0, height: 50 },
  ]) assert.throws(() => screenCropPixels(1000, 800, crop), /crop percentages/);
  assert.throws(() => screenCropPixels(2000, 2000, { left: 0, top: 0, width: 50, height: 50 }), /crop percentages/);
  assert.deepEqual(screenCropPixels(1, 1, { left: 99, top: 0, width: 1, height: 100 }),
    { left: 0, top: 0, width: 1, height: 1 });
});

test('requires the exact reviewed image revision and pixel bounds before applying a crop', () => {
  const crop = { left: 10, top: 25, width: 60, height: 50 };
  const review = { sourceRevision: 3, sourceUrl: 'blob:original', bounds: screenCropPixels(1000, 800, crop) };
  assert.equal(screenCropReviewMatches(review, 3, 'blob:original', 1000, 800, crop), true);
  assert.equal(screenCropReviewMatches(review, 4, 'blob:original', 1000, 800, crop), false);
  assert.equal(screenCropReviewMatches(review, 3, 'blob:replacement', 1000, 800, crop), false);
  assert.equal(screenCropReviewMatches(review, 3, 'blob:original', 1000, 800, { ...crop, left: 11 }), false);
  assert.equal(screenCropReviewMatches(review, 3, 'blob:original', 1000, 800, { ...crop, width: 95 }), false);
});

test('pointer selection updates the same bounded crop controls in either drag direction', () => {
  assert.deepEqual(screenCropFromDrag(20, 10, 120, 60, 200, 100), { left: 10, top: 10, width: 50, height: 50 });
  assert.deepEqual(screenCropFromDrag(120, 60, 20, 10, 200, 100), { left: 10, top: 10, width: 50, height: 50 });
  assert.deepEqual(screenCropFromDrag(-20, 10, 220, 100, 200, 100), { left: 0, top: 10, width: 100, height: 90 });
  assert.equal(screenCropFromDrag(20, 10, 21, 60, 200, 100), null);
  assert.equal(screenCropFromDrag(20, 10, 120, 11, 200, 100), null);
  assert.equal(screenCropFromDrag(20, 10, 120, 60, 0, 100), null);
});

test('visual outline follows the exact rounded pixel crop', () => {
  const crop = { left: 50, top: 50, width: 50, height: 50 };
  const outline = screenCropOverlay(3, 3, crop);
  assert.equal(Math.round(outline.left * 3 / 100), 1);
  assert.equal(Math.round(outline.top * 3 / 100), 1);
  assert.equal(Math.round(outline.width * 3 / 100), 2);
  assert.equal(Math.round(outline.height * 3 / 100), 2);
  assert.throws(() => screenCropOverlay(100, 100, { ...crop, width: 60 }), /crop percentages/);
});
