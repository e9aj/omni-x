import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/guardian-finding-correction.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { canCorrectFinding, prepareFindingCorrection, findingCorrectionMatches } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const finding = { id: 'finding', assessment_id: 'assessment', updated: 2, state: 'triaged', source: 'Manual review',
  title: 'Original', severity: 'low', summary: 'Summary', recommendation: 'Review' };
const assessment = { id: 'assessment', updated: 3, state: 'authorised', authorization_expires: 9999999999, findings: [finding] };
const draft = { title: 'Corrected', severity: 'low', summary: 'Summary', recommendation: 'Review' };

test('review is bound to exact draft and saved revisions', () => {
  const review = prepareFindingCorrection(assessment, finding, draft);
  assert.equal(findingCorrectionMatches(review, assessment, finding, draft), true);
  assert.equal(findingCorrectionMatches(review, { ...assessment, updated: 4 }, finding, draft), false);
  assert.equal(findingCorrectionMatches(review, assessment, finding, { ...draft, title: 'Another' }), false);
  assert.equal('source' in review || 'target' in review, false);
});

test('foreign, expired, imported and decided findings cannot be corrected', () => {
  assert.equal(canCorrectFinding({ ...assessment, authorization_expires: 1 }, finding), false);
  for (const patch of [{ source: 'Imported SARIF; test' }, { state: 'fixed' }, { remediation: {} }, { assessment_id: 'other' }]) {
    assert.equal(canCorrectFinding(assessment, { ...finding, ...patch }), false);
  }
  assert.throws(() => prepareFindingCorrection(assessment, finding, { ...draft, title: '' }));
  assert.throws(() => prepareFindingCorrection(assessment, finding, { ...draft, title: 'Original' }));
});
