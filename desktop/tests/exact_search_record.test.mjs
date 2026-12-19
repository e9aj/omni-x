import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/exact-search-record.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { exactSearchRecord } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const id = '12345678-1234-4234-9234-123456789abc';

test('search navigation chooses exactly one fresh saved record', () => {
  const current = { id, name: 'Current saved workflow' };
  assert.equal(exactSearchRecord([{ id: '87654321-4321-4321-8321-abcdefabcdef' }, current], id, 'workflow'), current);
});

test('search navigation rejects missing, duplicate and malformed records', () => {
  assert.throws(() => exactSearchRecord([], id, 'workflow'), /unavailable/);
  assert.throws(() => exactSearchRecord([{ id }, { id }], id, 'workflow'), /unavailable/);
  assert.throws(() => exactSearchRecord([{ name: 'missing ID' }], id, 'workflow'), /verified/);
  assert.throws(() => exactSearchRecord([{ id }], 'other', 'workflow'), /verified/);
});
