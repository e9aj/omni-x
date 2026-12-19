import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-image-redaction.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { redactScreenImagePixels } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('replaces only the exact selected pixels with opaque black, without mutating the source', () => {
  const pixels = new Uint8ClampedArray([
    1, 2, 3, 255, 4, 5, 6, 127, 7, 8, 9, 255,
    10, 11, 12, 255, 13, 14, 15, 0, 16, 17, 18, 255,
  ]);
  const copy = new Uint8ClampedArray(pixels);
  const redacted = redactScreenImagePixels(pixels, 3, 2, { left: 1, top: 0, width: 1, height: 2 });
  assert.deepEqual(pixels, copy);
  assert.deepEqual(Array.from(redacted), [
    1, 2, 3, 255, 0, 0, 0, 255, 7, 8, 9, 255,
    10, 11, 12, 255, 0, 0, 0, 255, 16, 17, 18, 255,
  ]);
});

test('rejects malformed regions and pixel buffers before redacting', () => {
  const source = new Uint8ClampedArray(16);
  for (const region of [{ left: -1, top: 0, width: 1, height: 1 }, { left: 1, top: 1, width: 2, height: 1 },
    { left: 0, top: 0, width: 0, height: 1 }, { left: 0.5, top: 0, width: 1, height: 1 }]) {
    assert.throws(() => redactScreenImagePixels(source, 2, 2, region), /invalid/);
  }
  assert.throws(() => redactScreenImagePixels(new Uint8ClampedArray(15), 2, 2, { left: 0, top: 0, width: 1, height: 1 }), /invalid/);
  assert.throws(() => redactScreenImagePixels(source, 2_000, 2_000, { left: 0, top: 0, width: 1, height: 1 }), /invalid/);
});
