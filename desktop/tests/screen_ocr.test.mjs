import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-ocr.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { requireScreenOcrResult } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('accepts bounded OCR text, including an empty successful result', () => {
  assert.deepEqual(requireScreenOcrResult({ text: 'Visible label', characters: 13, truncated: false }),
    { text: 'Visible label', characters: 13, truncated: false });
  assert.deepEqual(requireScreenOcrResult({ text: '', characters: 0, truncated: false }),
    { text: '', characters: 0, truncated: false });
});

test('rejects malformed OCR results before reviewed text can be replaced', () => {
  for (const value of [null, [], { text: 'x' }, { text: 'x'.repeat(20_001), characters: 20_001, truncated: true },
    { text: 'x', characters: -1, truncated: false }, { text: 'x', characters: 1.5, truncated: false },
    { text: 'x', characters: 1, truncated: 'false' }]) {
    assert.throws(() => requireScreenOcrResult(value), /invalid response/);
  }
});
