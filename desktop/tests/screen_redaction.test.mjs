import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-redaction.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { redactScreenTextSelection } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('replaces only the user-selected range and preserves surrounding text', () => {
  assert.equal(redactScreenTextSelection('Account 1234, approved', 8, 12), 'Account [REDACTED], approved');
  assert.equal(redactScreenTextSelection('secret', 0, 6), '[REDACTED]');
});

test('rejects empty, invalid and size-expanding selections', () => {
  for (const [text, start, end] of [
    ['secret', 2, 2], ['secret', -1, 2], ['secret', 4, 2], ['secret', 0, 7], ['secret', 0.5, 2],
  ]) assert.throws(() => redactScreenTextSelection(text, start, end), /Select text/);
  assert.throws(() => redactScreenTextSelection('x'.repeat(20_000), 0, 1), /exceed the screenshot text limit/);
});
