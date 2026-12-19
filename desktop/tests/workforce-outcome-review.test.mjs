import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/workforce-outcome-review.ts', import.meta.url), 'utf8');
const monitorSource = await readFile(new URL('../src/workforce-applied-monitor.ts', import.meta.url), 'utf8');
const options = { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } };
const dataModule = (js) => `data:text/javascript;base64,${Buffer.from(js).toString('base64')}`;
const monitor = dataModule(ts.transpileModule(monitorSource, options).outputText);
const js = ts.transpileModule(source, options).outputText.replace('"./workforce-applied-monitor"', JSON.stringify(monitor));
const { requireWorkforceOutcomeReview, requireOutcomePage } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const digest = 'a'.repeat(64), revision = 'b'.repeat(64), proposalId = '12345678-1234-1234-1234-123456789abc';
const cohort = { sample_count: 1, sample_sha256: digest, review_sha256: digest, sample_truncated: false, entries_truncated: false,
  entries: [{ task_id: '12345678-1234-1234-1234-123456789abc', state: 'failed', attempts: 1,
    duration_seconds: 2, owner_rating: null, provider_reported_tokens: 30 }] };
const review = { proposal_id: proposalId, baseline: cohort, follow_up: cohort, baseline_expected_sha256: digest, applied_revision: revision,
  provenance: 'bounded_local_outcome_metadata_no_task_content_or_execution',
  applied_monitor: { status: 'unverifiable', revision: null, source_revision: null, matched: null,
    provenance: 'exact_applied_definition_matched_observations_no_execution' }, restored_monitor: null,
  candidate_comparison: { status: 'no_historical_candidate', candidate_revision: null, baseline: null,
    candidate: null, deltas: null, matched: null, token_route_comparable: false,
    provenance: 'historical_equivalent_definition_except_revision_token_no_execution' } };

test('accepts bounded metadata only for the exact saved revision and baseline', () => {
  assert.deepEqual(requireWorkforceOutcomeReview(review, revision, proposalId), review);
  assert.throws(() => requireWorkforceOutcomeReview(review, null, proposalId));
  assert.throws(() => requireWorkforceOutcomeReview(review, revision, 'other'));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, baseline_expected_sha256: 'c'.repeat(64) }, revision, proposalId));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, candidate_comparison: undefined }, revision, proposalId));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, applied_monitor: null }, revision, proposalId));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, candidate_comparison: {
    ...review.candidate_comparison, token_route_comparable: true,
  } }, revision, proposalId));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, baseline: { ...cohort, sample_count: 21 } }, revision, proposalId));
  assert.throws(() => requireWorkforceOutcomeReview({ ...review, baseline: { ...cohort, entries: [{ ...cohort.entries[0], owner_rating: 9 }] } }, revision, proposalId));
});

test('outcome pages must match the exact reviewed metadata snapshot', () => {
  const page = { proposal_id: proposalId, cohort: 'baseline', offset: 0, sample_count: 1,
    sample_sha256: digest, review_sha256: digest, entries: cohort.entries, next_offset: null };
  assert.deepEqual(requireOutcomePage(page, review, 'baseline', 0), page);
  assert.throws(() => requireOutcomePage({ ...page, review_sha256: 'c'.repeat(64) }, review, 'baseline', 0));
  assert.throws(() => requireOutcomePage(page, review, 'follow_up', 0));
  assert.throws(() => requireOutcomePage({ ...page, entries: [{ ...cohort.entries[0], owner_rating: 9 }] }, review, 'baseline', 0));
});
