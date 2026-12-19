import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/diagnostics-export.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { buildDiagnosticsExport } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const snapshot = { version: '0.1.0', database_check: 'passed', captured_at: 1700000000,
  queued_jobs: 3, running_jobs: 1, active_goals: 2, queue_items_needing_review: 4,
  prompt: 'private fixture', credential: 'synthetic fixture' };

test('export includes only selected allowlisted fields in deterministic order', () => {
  const json = buildDiagnosticsExport(snapshot, ['database_check', 'version']);
  assert.deepEqual(JSON.parse(json), { format: 'omnix-diagnostics-v2', version: '0.1.0', database_check: 'passed' });
  assert.equal(json.includes('private fixture'), false);
  assert.equal(json.includes('queued_jobs'), false);
  assert.equal(buildDiagnosticsExport(snapshot, ['version', 'database_check']), json);
  assert.deepEqual(JSON.parse(buildDiagnosticsExport(snapshot, ['queued_jobs'])), { format: 'omnix-diagnostics-v2', queued_jobs: 3 });
});

test('unrecognised, duplicate and malformed fields fail closed', () => {
  for (const fields of [[], ['prompt'], ['version', 'version'], ['__proto__']]) {
    assert.throws(() => buildDiagnosticsExport(snapshot, fields));
  }
  for (const [field, value] of [['version', 'private/path'], ['database_check', 'unknown'],
    ['captured_at', Infinity], ['queued_jobs', -1], ['running_jobs', 1.5]]) {
    assert.throws(() => buildDiagnosticsExport({ ...snapshot, [field]: value }, [field]));
  }
});
