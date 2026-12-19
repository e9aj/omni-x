import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/migration-search.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseMigrationTitleSearch } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const hash = 'a'.repeat(64);
const result = { source_sha256: hash, matches: [{ id: 'later@200', title: 'Project discussion', message_count: 2, import_truncated: false, page_offset: 200 }], title_matches: 2, offset: 0, limit: 50, next_offset: null, truncated: false };

test('accepts only bounded title metadata from the exact inspected export', () => {
  assert.deepEqual(parseMigrationTitleSearch(result, hash, 0), result);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], preview: 'private message' }] }, hash, 0), /result was invalid/);
  assert.throws(() => parseMigrationTitleSearch({ ...result, source_sha256: 'b'.repeat(64) }, hash, 0), /response was invalid/);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], page_offset: 0 }] }, hash, 0), /result was invalid/);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [result.matches[0], result.matches[0]] }, hash, 0), /result was invalid/);
  const unicodeTitle = '🧭'.repeat(200);
  assert.deepEqual(parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], title: unicodeTitle }] }, hash, 0).matches[0].title, unicodeTitle);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], title: unicodeTitle + '🧭' }] }, hash, 0), /result was invalid/);
  assert.throws(() => parseMigrationTitleSearch(result, hash, 50), /response was invalid/);
  const later = { ...result, matches: [{ ...result.matches[0], id: 'later@200' }], title_matches: 121, offset: 100, next_offset: null, truncated: false };
  assert.deepEqual(parseMigrationTitleSearch(later, hash, 100), later);
  assert.throws(() => parseMigrationTitleSearch({ ...later, next_offset: 150, truncated: true }, hash, 100), /response was invalid/);
});
