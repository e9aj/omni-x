import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/markdown-import-confirmation.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { markdownImportConfirmation, matchesMarkdownImportConfirmation } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const inspected = { source_sha256: 'a'.repeat(64), note_sha256: 'b'.repeat(64), note_bytes: 9200, characters: 9000 };

test('complete-file import confirmation binds the exact reviewed source and destination', () => {
  const confirmed = markdownImportConfirmation(' source.md ', ' imports/note.md ', inspected);
  assert.equal(matchesMarkdownImportConfirmation(confirmed, 'source.md', 'imports/note.md', inspected), true);
  assert.equal(matchesMarkdownImportConfirmation(confirmed, 'other.md', 'imports/note.md', inspected), false);
  assert.equal(matchesMarkdownImportConfirmation(confirmed, 'source.md', 'imports/other.md', inspected), false);
  assert.equal(matchesMarkdownImportConfirmation(confirmed, 'source.md', 'imports/note.md', { ...inspected, note_sha256: 'c'.repeat(64) }), false);
  assert.equal(matchesMarkdownImportConfirmation(confirmed, 'source.md', 'imports/note.md', { ...inspected, note_bytes: 9201 }), false);
  assert.equal(matchesMarkdownImportConfirmation(undefined, 'source.md', 'imports/note.md', inspected), false);
});
