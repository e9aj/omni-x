import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/guardian-retest-inspection.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { requireRetestInspection } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const expected = { assessmentId: 'assessment', findingId: 'finding', updated: 4, eventId: 3, outcome: 'fail' };
const valid = { assessment_id: 'assessment', finding_id: 'finding', updated: 4, event_id: 3, created: 2,
  expected_plan_updated: 1, provenance: 'owner_attested_unverified', outcome: 'fail',
  method: 'Manual review', reference: 'Local ticket', observation: 'Synthetic result' };

test('accepts only the exact saved owner observation', () => {
  assert.deepEqual(requireRetestInspection(valid, expected), valid);
  for (const change of [{ event_id: 4 }, { updated: 5 }, { finding_id: 'other' }, { outcome: 'inconclusive' },
    { provenance: 'verified' }, { observation: '' }, { method: 'bad\ntext' }, { expected_plan_updated: 0 }]) {
    assert.throws(() => requireRetestInspection({ ...valid, ...change }, expected));
  }
});
