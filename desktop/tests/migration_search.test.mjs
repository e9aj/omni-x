import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/migration-search.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseMigrationTitleSearch } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const hash = 'a'.repeat(64);
const result = { source_sha256: hash, matches: [{ id: 'later@200', title: 'Project discussion', message_count: 2, import_truncated: false, page_offset: 200 }], title_matches: 1, limit: 50, truncated: false };

test('accepts only bounded title metadata from the exact inspected export', () => {
  assert.deepEqual(parseMigrationTitleSearch(result, hash), result);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], preview: 'private message' }] }, hash), /result was invalid/);
  assert.throws(() => parseMigrationTitleSearch({ ...result, source_sha256: 'b'.repeat(64) }, hash), /response was invalid/);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], page_offset: 0 }] }, hash), /result was invalid/);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [result.matches[0], result.matches[0]], title_matches: 2 }, hash), /result was invalid/);
  const unicodeTitle = '🧭'.repeat(200);
  assert.deepEqual(parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], title: unicodeTitle }] }, hash).matches[0].title, unicodeTitle);
  assert.throws(() => parseMigrationTitleSearch({ ...result, matches: [{ ...result.matches[0], title: unicodeTitle + '🧭' }] }, hash), /result was invalid/);
});
