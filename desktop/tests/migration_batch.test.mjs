import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/migration-batch.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { updateMigrationBatchSelection, planMigrationBatch } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const hash = 'a'.repeat(64);
const item = (position) => ({ id: `conversation-${position}@${position}`, title: `Conversation ${position}`, preview: `Preview ${position}`, message_count: 2, preview_truncated: false, import_truncated: false });

test('keeps exact-hash selections across pages and orders destinations by export position', () => {
  let selected = updateMigrationBatchSelection([], item(200), hash, true);
  selected = updateMigrationBatchSelection(selected, item(0), hash, true);
  assert.equal(selected.length, 2);
  assert.deepEqual(planMigrationBatch('imports/batch', hash, selected), [
    { conversation_id: 'conversation-0@0', title: 'Conversation 0', message_count: 2, destination: 'imports/batch/conversation-001.md' },
    { conversation_id: 'conversation-200@200', title: 'Conversation 200', message_count: 2, destination: 'imports/batch/conversation-201.md' },
  ]);
  assert.equal(updateMigrationBatchSelection(selected, item(0), hash, false).length, 1);
  assert.equal(updateMigrationBatchSelection(selected, item(200), hash, true).length, 2);
});

test('rejects stale source, duplicate destination positions, unsafe folders and overlarge batches', () => {
  const selected = updateMigrationBatchSelection([], item(0), hash, true);
  assert.deepEqual(planMigrationBatch('imports/batch', 'b'.repeat(64), selected), []);
  assert.deepEqual(planMigrationBatch('../private', hash, selected), []);
  assert.deepEqual(planMigrationBatch('imports/batch', hash, [...selected, { ...item(0), id: 'another@0', source_sha256: hash }]), []);
  assert.deepEqual(planMigrationBatch('imports/batch', hash, [{ ...item(0), id: 'invalid@10000', source_sha256: hash }]), []);
  assert.throws(() => updateMigrationBatchSelection(selected, item(1), 'b'.repeat(64), true), /Export changed/);
  const ten = Array.from({ length: 10 }, (_, index) => ({ ...item(index), source_sha256: hash }));
  assert.throws(() => updateMigrationBatchSelection(ten, item(10), hash, true), /at most 10/);
});
