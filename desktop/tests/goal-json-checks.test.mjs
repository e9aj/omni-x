import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/goal-json-checks.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { goalCheckEvidence, requireGoalJsonCheck } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const binding = { goalId: 'goal', stepId: 'step', jobId: 'job', digest: 'a'.repeat(64) };
const response = { check: { goal_id: 'goal', step_id: 'step', job_id: 'job', result_sha256: binding.digest,
  method: 'local_json_pointer_check_no_execution', status: 'matched' } };
const inputs = [{ pointer: '/status', expected: '"ready"' }, { pointer: '/count', expected: '2' }];

test('requires the exact reviewed result for each local check', () => {
  assert.equal(requireGoalJsonCheck(response, binding), 'matched');
  for (const patch of [{ goal_id: 'other' }, { job_id: 'other' }, { result_sha256: 'b'.repeat(64) },
    { method: 'execute' }, { status: 'unknown' }]) {
    assert.throws(() => requireGoalJsonCheck({ check: { ...response.check, ...patch } }, binding));
  }
});

test('stages only complete distinct matched checks within the evidence limit', () => {
  const evidence = goalCheckEvidence(binding, inputs, ['matched', 'matched']);
  assert.ok(evidence.includes(binding.digest));
  assert.ok(evidence.includes('/count'));
  assert.equal(goalCheckEvidence(binding, inputs, ['matched', 'different']), null);
  assert.equal(goalCheckEvidence(binding, [inputs[0], inputs[0]], ['matched', 'matched']), null);
  assert.equal(goalCheckEvidence(binding, [inputs[0], { pointer: '/x~2', expected: '2' }], ['matched', 'matched']), null);
  assert.equal(goalCheckEvidence(binding, inputs.map((item) => ({ ...item, expected: 'x'.repeat(1000) })), ['matched', 'matched']), null);
  assert.equal(goalCheckEvidence({ ...binding, digest: 'wrong' }, inputs, ['matched', 'matched']), null);
});
