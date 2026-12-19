import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/security-worklist-export.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { reviewedSecurityWorklistCsv } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const id = '12345678-1234-4234-9234-123456789abc';
const finding = '87654321-4321-4321-8321-abcdefabcdef';
const accepted = 'abcdefab-cdef-4def-8def-123456789abc';
function fixture() {
  return {
    assessment_id: id, as_of_utc: '2026-12-19', provenance: 'saved_assessor_records_not_independently_verified',
    unresolved_count: 1, overdue_count: 1, critical_or_high_count: 1,
    accepted_review_count: 1, accepted_reviews_due_count: 1,
    items: [{ finding_id: finding, severity: 'high', state: 'triaged', due_date: '2026-12-18', timing: 'overdue' }],
    accepted_reviews: [{ finding_id: accepted, severity: 'medium', review_due_date: null, timing: 'missing' }],
  };
}

test('reviewed worklist exports only bounded assessor metadata and disclosure', () => {
  const data = fixture();
  const csv = reviewedSecurityWorklistCsv(data, structuredClone(data));
  assert.match(csv, /not independent verification/);
  assert.match(csv, new RegExp(`remediation,${finding},high,triaged,overdue,2026-12-18`));
  assert.match(csv, new RegExp(`accepted_risk_review,${accepted},medium,accepted,missing,`));
  assert.doesNotMatch(csv, /title|plan|summary|evidence/);
});

test('changed or forged worklist fails closed before download', () => {
  const preview = fixture();
  const changed = fixture(); changed.items[0].due_date = '2026-12-20';
  assert.throws(() => reviewedSecurityWorklistCsv(preview, changed), /changed or is invalid/);
  const injected = fixture(); injected.items[0].severity = 'high,secret';
  assert.throws(() => reviewedSecurityWorklistCsv(injected, structuredClone(injected)), /invalid finding row/);
  const badCount = fixture(); badCount.overdue_count = 0;
  assert.throws(() => reviewedSecurityWorklistCsv(badCount, structuredClone(badCount)), /counts do not match/);
});
