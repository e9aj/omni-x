import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const options = { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } };
const limits = await readFile(fileURLToPath(new URL('../src/screen-image-limits.ts', import.meta.url)), 'utf8');
const limitsJs = ts.transpileModule(limits, options).outputText;
const limitsUrl = `data:text/javascript;base64,${Buffer.from(limitsJs).toString('base64')}`;
const source = (await readFile(fileURLToPath(new URL('../src/screen-image-input.ts', import.meta.url)), 'utf8'))
  .replaceAll('"./screen-image-limits"', JSON.stringify(limitsUrl));
const javascript = ts.transpileModule(source, options).outputText;
const { MAX_SCREEN_IMAGE_FILE_BYTES, validateSelectedScreenImage, validateScreenImageDimensions, screenImageHeaderDimensions, safeScreenImageInputError } =
  await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('explicit local screenshot selection accepts only bounded raster signatures', () => {
  const png = Uint8Array.from([137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 0]);
  const jpeg = Uint8Array.from([255, 216, 255, 224, 0, 0, 0, 0, 0, 0, 0, 0]);
  const webp = Uint8Array.from([82, 73, 70, 70, 1, 2, 3, 4, 87, 69, 66, 80]);
  assert.equal(validateSelectedScreenImage(png, 1024, 'image/png'), 'image/png');
  assert.equal(validateSelectedScreenImage(jpeg, 1024, ''), 'image/jpeg');
  assert.equal(validateSelectedScreenImage(webp, MAX_SCREEN_IMAGE_FILE_BYTES, 'image/webp'), 'image/webp');
  assert.throws(() => validateSelectedScreenImage(png, MAX_SCREEN_IMAGE_FILE_BYTES + 1, 'image/png'), /8 MB/);
  assert.throws(() => validateSelectedScreenImage(png, 0, 'image/png'), /8 MB/);
  assert.throws(() => validateSelectedScreenImage(png, 1024, 'image/jpeg'), /PNG, JPEG or WebP/);
  assert.throws(() => validateSelectedScreenImage(new TextEncoder().encode('<svg></svg>'), 1024, 'image/png'), /PNG, JPEG or WebP/);
  assert.throws(() => validateSelectedScreenImage(Uint8Array.from([137, 80, 78]), 1024, 'image/png'), /PNG, JPEG or WebP/);
});

test('selected screenshot dimensions enforce the same decoded pixel ceiling as clipboard images', () => {
  assert.doesNotThrow(() => validateScreenImageDimensions(2000, 1000));
  for (const [width, height] of [[2001, 1000], [0, 1], [1, -1], [NaN, 100], [Infinity, 1]]) {
    assert.throws(() => validateScreenImageDimensions(width, height), /2 MP/);
  }
});

test('image headers enforce the pixel ceiling before untrusted bytes reach the decoder', () => {
  const png = Uint8Array.from([137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 7, 208, 0, 0, 3, 232]);
  assert.deepEqual(screenImageHeaderDimensions(png, 'image/png'), { width: 2000, height: 1000 });
  png[19] = 209;
  assert.throws(() => screenImageHeaderDimensions(png, 'image/png'), /2 MP/);
  const jpeg = Uint8Array.from([255, 216, 255, 224, 0, 4, 0, 0, 255, 192, 0, 11, 8, 3, 232, 7, 208, 3, 1, 17, 0]);
  assert.deepEqual(screenImageHeaderDimensions(jpeg, 'image/jpeg'), { width: 2000, height: 1000 });
  const webp = Uint8Array.from([82, 73, 70, 70, 22, 0, 0, 0, 87, 69, 66, 80, 86, 80, 56, 88, 10, 0, 0, 0, 0, 0, 0, 0, 207, 7, 0, 231, 3, 0]);
  assert.deepEqual(screenImageHeaderDimensions(webp, 'image/webp'), { width: 2000, height: 1000 });
  webp[20] = 0x02;
  assert.throws(() => screenImageHeaderDimensions(webp, 'image/webp'), /Animated/);
  assert.throws(() => screenImageHeaderDimensions(Uint8Array.from([255, 216, 255]), 'image/jpeg'), /incomplete/);
});

test('decoder errors are not allowed to reveal private file paths in the review status', () => {
  assert.equal(safeScreenImageInputError(new Error('C:\\private\\screen.png failed')), 'The selected image could not be decoded locally.');
  assert.equal(safeScreenImageInputError(new Error('Screenshot exceeds the 2 MP local review limit.')), 'Screenshot exceeds the 2 MP local review limit.');
});
