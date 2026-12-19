import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/security-closure-review.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseSecurityClosureReview } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

const review = { assessment_id: 'fixture-id', state: 'active', updated: 42,
  as_of_utc: '2026-12-19', snapshot_sha256: 'a'.repeat(64), total_findings: 3,
  unresolved_count: 1, critical_or_high_unresolved_count: 1, accepted_reviews_due_count: 1,
  fixed_count: 1, provenance: 'saved_assessor_records_not_independently_verified' };

test('accepts exact metadata for the selected assessment revision', () => {
  assert.deepEqual(parseSecurityClosureReview({ review }, 'fixture-id', 'active', 42), review);
});

test('rejects a stale review, fabricated counts or raw evidence', () => {
  for (const candidate of [
    { ...review, updated: 43 },
    { ...review, assessment_id: 'other' },
    { ...review, unresolved_count: 4 },
    { ...review, critical_or_high_unresolved_count: 2 },
    { ...review, raw_summary: 'private-synthetic-marker' },
  ]) assert.throws(() => parseSecurityClosureReview({ review: candidate }, 'fixture-id', 'active', 42), /invalid/);
});
