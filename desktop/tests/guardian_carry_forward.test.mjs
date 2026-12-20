import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/guardian-carry-forward.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { prepareGuardianCarryForward: prepare, guardianCarryForwardMatches: matches } = await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);
const finding = { id: 'finding', assessment_id: 'old', updated: 2, target: 'workspace://current', title: 'Observation', severity: 'low', summary: 'Summary', recommendation: 'Review', state: 'fixed' };
const prior = { id: 'old', updated: 3, findings: [finding] };
const destination = { id: 'new', updated: 4, state: 'authorised', authorization_expires: 9999999999, targets: ['workspace://current'] };
const draft = { title: finding.title, severity: finding.severity, summary: finding.summary, recommendation: finding.recommendation };

test('review is bound to exact source and destination revisions without copying decisions', () => {
  const review = prepare(destination, prior, finding, draft);
  assert.equal(matches(review, destination, prior, finding, draft), true);
  assert.equal(matches(review, { ...destination, updated: 5 }, prior, finding, draft), false);
  assert.equal(matches(review, destination, { ...prior, updated: 5 }, finding, draft), false);
  assert.equal(matches(review, destination, prior, finding, { ...draft, summary: 'Changed' }), false);
  assert.equal('state' in review, false);
});

test('scope, expiry, source ownership and bounded text fail closed', () => {
  for (const change of [{ targets: ['workspace://other'] }, { authorization_expires: 1 }, { state: 'closed' }, { id: 'old' }]) {
    assert.throws(() => prepare({ ...destination, ...change }, prior, finding, draft));
  }
  assert.throws(() => prepare(destination, prior, { ...finding, assessment_id: 'other' }, draft));
  assert.throws(() => prepare(destination, prior, finding, { ...draft, title: 'x'.repeat(161) }));
});
