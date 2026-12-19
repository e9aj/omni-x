import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/studio-brain-copy.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { prepareStudioBrainCopy } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('stages an exact saved note as an untrusted editable copy with safe provenance', () => {
  const content = '# Existing source\n\nOriginal material.\n';
  const result = prepareStudioBrainCopy('projects/Project A/source`note.md', content);
  assert.equal(result.title, 'source`note');
  assert.equal(result.content, content);
  assert.equal(result.sourcePath, 'projects/Project A/source`note.md');
  assert.match(result.provenance, /untrusted note content/);
  assert.match(result.provenance, /\\u0060note\.md/);
  assert.doesNotMatch(result.provenance, /source`note/);
  const separator = prepareStudioBrainCopy('projects/line\u2028break.md', content);
  assert.match(separator.provenance, /\\u2028/);
  assert.doesNotMatch(separator.provenance, /\u2028/);
});

test('rejects oversized, empty and unsafe sources without shortening the copy', () => {
  assert.throws(() => prepareStudioBrainCopy('notes/large.md', 'x'.repeat(100_001)), /1–100,000/);
  assert.throws(() => prepareStudioBrainCopy('notes/blank.md', '  '), /1–100,000/);
  for (const path of ['../secret.md', '/absolute.md', 'C:\\secret.md', 'folder//note.md', 'line\nbreak.md']) {
    assert.throws(() => prepareStudioBrainCopy(path, 'content'), /valid saved Brain note/);
  }
});
