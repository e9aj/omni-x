import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const options = { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } };
const compile = (source) => ts.transpileModule(source, options).outputText;
const url = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`;
const batch = url(compile(await readFile(new URL('../src/migration-batch.ts', import.meta.url), 'utf8')));
const source = (await readFile(new URL('../src/migration-selection-plan.ts', import.meta.url), 'utf8'))
  .replace(/"\.\/migration-batch(?:\.ts)?"/g, JSON.stringify(batch));
const { makeMigrationSelectionPlan, readMigrationSelectionPlan, writeMigrationSelectionPlan, restoreMigrationSelectionPlan } = await import(url(compile(source)));
const hash = 'a'.repeat(64);
const item = (position) => ({ id: `private-id@${position}`, title: 'Private title', preview: 'Private preview',
  message_count: 2, preview_truncated: false, import_truncated: false, source_sha256: hash });

test('saves only bounded position metadata and restores fresh pages without review receipts', async () => {
  let saved = null;
  const store = { getItem: () => saved, setItem: (_key, value) => { saved = value; }, removeItem: () => { saved = null; } };
  const plan = makeMigrationSelectionPlan(hash, 'imports/batch', [item(201), item(1)]);
  writeMigrationSelectionPlan(store, plan);
  assert.equal(saved.includes('Private'), false);
  assert.equal(saved.includes('private-id'), false);
  assert.deepEqual(readMigrationSelectionPlan(store).positions, [1, 201]);
  const offsets = [];
  const restored = await restoreMigrationSelectionPlan(plan, hash, async (offset) => {
    offsets.push(offset);
    return { source_sha256: hash, offset, total_conversations: 202, conversations: [item(offset + 1)] };
  });
  assert.deepEqual(offsets, [0, 200]);
  assert.deepEqual(restored.map((entry) => entry.id), ['private-id@1', 'private-id@201']);
  assert.equal(restored.some((entry) => 'content_sha256' in entry), false);
});

test('changed sources, missing selections, unsafe folders and malformed pages fail closed', async () => {
  const plan = makeMigrationSelectionPlan(hash, 'imports/batch', [item(1)]);
  assert.throws(() => makeMigrationSelectionPlan(hash, '../escape', [item(1)]));
  assert.throws(() => makeMigrationSelectionPlan(hash, 'imports', [item(1), item(1)]));
  await assert.rejects(restoreMigrationSelectionPlan(plan, 'b'.repeat(64), async () => assert.fail('must not read')));
  await assert.rejects(restoreMigrationSelectionPlan(plan, hash, async () => ({ source_sha256: 'b'.repeat(64), offset: 0, total_conversations: 2, conversations: [item(1)] })));
  await assert.rejects(restoreMigrationSelectionPlan(plan, hash, async () => ({ source_sha256: hash, offset: 0, total_conversations: 2, conversations: [] })));
  await assert.rejects(restoreMigrationSelectionPlan(plan, hash, async () => ({ source_sha256: hash, offset: 0, total_conversations: 2, conversations: [item(1), item(1)] })));
  assert.throws(() => readMigrationSelectionPlan({ getItem: () => '{bad' }));
});
