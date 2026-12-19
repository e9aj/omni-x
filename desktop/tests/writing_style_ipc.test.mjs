import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/writing-style.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { normaliseWritingStyleProfile, toBackendWritingStyleProfile } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('reviewed local style uses the exact allowlisted IPC keys', () => {
  const saved = normaliseWritingStyleProfile({ version: 1, sentenceLength: 'short', formatting: 'bullets', voice: 'first-person', contractions: 'some' });
  assert.deepEqual(toBackendWritingStyleProfile(saved), {
    version: 1,
    sentence_length: 'short',
    formatting: 'bullets',
    voice: 'first-person',
    contractions: 'some',
  });
  assert.equal(Object.hasOwn(toBackendWritingStyleProfile(saved), 'sentenceLength'), false);
});
