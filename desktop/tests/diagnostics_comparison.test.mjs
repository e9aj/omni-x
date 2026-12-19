import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/diagnostics-comparison.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { compareLocalDiagnostics } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const earlier = { version: 'fixture', captured_at: 10, database_check: 'passed', queued_jobs: 2,
  running_jobs: 1, active_goals: 1, queue_items_needing_review: 3 };

test('compares only measured local counts and discloses database and version changes', () => {
  const current = { ...earlier, captured_at: 20, database_check: 'failed', queued_jobs: 1, queue_items_needing_review: 4, version: 'fixture-next' };
  const comparison = compareLocalDiagnostics(earlier, current);
  assert.deepEqual(comparison.counts.map((item) => item.change), [-1, 0, 0, 1]);
  assert.equal(comparison.database_before, 'passed');
  assert.equal(comparison.database_after, 'failed');
  assert.equal(comparison.version_changed, true);
  assert.equal(JSON.stringify(comparison).includes('prompt'), false);
});

test('rejects stale time and invalid counts instead of inventing a trend', () => {
  assert.throws(() => compareLocalDiagnostics(earlier, { ...earlier }), /cannot be compared/);
  assert.throws(() => compareLocalDiagnostics(earlier, { ...earlier, captured_at: 20, queued_jobs: -1 }), /cannot be compared/);
});
