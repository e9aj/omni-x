import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/workforce-outcome-review.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { requireWorkforceOutcomeReview } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const digest = 'a'.repeat(64), revision = 'b'.repeat(64);
const cohort = { sample_count: 1, sample_sha256: digest, sample_truncated: false, entries_truncated: false,
  entries: [{ task_id: '12345678-1234-1234-1234-123456789abc', state: 'failed', attempts: 1,
    duration_seconds: 2, owner_rating: null, provider_reported_tokens: 30 }] };
const review = { baseline: cohort, follow_up: cohort, baseline_expected_sha256: digest, applied_revision: revision,
  provenance: 'bounded_local_outcome_metadata_no_task_content_or_execution' };

test('accepts bounded metadata only for the exact saved revision and baseline', () => {
  assert.deepEqual(requireWorkforceOutcomeReview(review, revision), review);
  assert.throws(() => requireWorkforceOutcomeReview(review, null));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, baseline_expected_sha256: 'c'.repeat(64) }, revision));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, baseline: { ...cohort, sample_count: 21 } }, revision));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, baseline: { ...cohort, entries: [{ ...cohort.entries[0], owner_rating: 9 }] } }, revision));
});
