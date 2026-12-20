import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const options = { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } };
const compile = source => ts.transpileModule(source, options).outputText;
const moduleUrl = source => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`;
// Data URLs have no relative filesystem base. Resolve the local dependency
// explicitly so this exercises the same parser on all supported Node versions.
const tokenEvidence = moduleUrl(compile(await readFile(new URL('../src/workforce-token-regression.ts', import.meta.url), 'utf8')));
const source = (await readFile(new URL('../src/workforce-proposal-history.ts', import.meta.url), 'utf8'))
  .replace(/"\.\/workforce-token-regression(?:\.ts)?"/g, JSON.stringify(tokenEvidence));
const { parseWorkforceProposalHistory } = await import(moduleUrl(compile(source)));
const id = '11111111-1111-4111-8111-111111111111';
const digest = 'a'.repeat(64);
const evidence = { signal: 'repeated_failures', source_revision: digest, settled_tasks: 3, failed_tasks: 2,
  failed_rate: 0.6667, average_settled_attempts: 1, average_duration_seconds: 4,
  duration_samples: 3, average_user_rating: null, rating_count: 0, low_rating_signal: false,
  average_provider_reported_tokens: 120, provider_reported_token_samples: 2,
  comparison_note: 'Observational baseline; task mix and provider conditions are uncontrolled.' };

test('projects only saved aggregate proposal evidence and decisions', () => {
  const result = parseWorkforceProposalHistory({ proposal_id: id, truncated: false, older_cursor: null,
    historical_baseline_recorded: true, events: [
      { id: 1, kind: 'generated', created: 10, evidence_sha256: digest, evidence },
      { id: 2, kind: 'refreshed', created: 20, evidence_sha256: digest, previous_evidence_sha256: digest,
        approval_revoked: true, evidence },
      { id: 3, kind: 'approved', created: 30, evidence_sha256: digest },
      { id: 4, kind: 'rejected', created: 32, evidence_sha256: digest, reason_category: 'wrong_role' },
      { id: 5, kind: 'withdrawn', created: 35, evidence_sha256: digest },
      { id: 6, kind: 'applied', created: 40, evidence_sha256: digest, applied_revision: digest },
      { id: 7, kind: 'rolled_back', created: 50, applied_revision: digest },
    ] }, id);
  assert.deepEqual(result.events.map((event) => event.kind), ['generated', 'refreshed', 'approved', 'rejected', 'withdrawn', 'applied', 'rolled_back']);
  assert.equal(result.events[3].reason_category, 'wrong_role');
  assert.equal(result.events[0].evidence.settled_tasks, 3);
  assert.equal('source_revision' in result.events[0].evidence, false);
  assert.equal('comparison_note' in result.events[0].evidence, false);
  assert.equal(result.events[1].approval_revoked, true);
});

test('rejects raw task fields, wrong proposal identity and unrecognised events', () => {
  const base = { proposal_id: id, truncated: false, older_cursor: null, historical_baseline_recorded: true,
    events: [{ id: 1, kind: 'generated', created: 10, evidence_sha256: digest, evidence }] };
  assert.throws(() => parseWorkforceProposalHistory({ ...base, events: [
    { ...base.events[0], private_prompt: 'private task' }] }, id), /event is invalid/);
  assert.throws(() => parseWorkforceProposalHistory({ ...base, events: [
    { ...base.events[0], evidence: { ...evidence, private_result: 'private output' } }] }, id), /aggregate is invalid/);
  assert.throws(() => parseWorkforceProposalHistory(base, '22222222-2222-4222-8222-222222222222'), /history is invalid/);
  assert.throws(() => parseWorkforceProposalHistory({ ...base, events: [
    { kind: 'executed', created: 10 }] }, id), /event is invalid/);
  assert.throws(() => parseWorkforceProposalHistory({ ...base, events: [
    { kind: 'withdrawn', created: 10, evidence_sha256: digest, private_reason: 'owner note' }] }, id), /event is invalid/);
  assert.throws(() => parseWorkforceProposalHistory({ ...base, events: [
    { kind: 'rejected', created: 10, evidence_sha256: digest, reason_category: 'private owner note' }] }, id), /event is invalid/);
});

test('retains an honest legacy and truncated-history disclosure', () => {
  const result = parseWorkforceProposalHistory({ proposal_id: id, truncated: false, older_cursor: null,
    historical_baseline_recorded: false, events: [] }, id);
  assert.equal(result.truncated, false);
  assert.equal(result.historical_baseline_recorded, false);
});

test('accepts bounded cohort digests for a reopened rejection without exposing task data', () => {
  const aggregate = { ...evidence, sampled_task_ids_sha256: digest, provider_model_fingerprint: null,
    rating_corrections_sha256: digest };
  const page = { proposal_id: id, truncated: false, older_cursor: null, historical_baseline_recorded: true,
    events: [{ id: 2, kind: 'reopened', created: 20, evidence_sha256: digest,
      previous_evidence_sha256: digest, approval_revoked: false, evidence: aggregate }] };
  const result = parseWorkforceProposalHistory(page, id);
  assert.equal(result.events[0].kind, 'reopened');
  assert.equal('sampled_task_ids_sha256' in result.events[0].evidence, false);
  assert.throws(() => parseWorkforceProposalHistory({ ...page, events: [
    { ...page.events[0], evidence: { ...aggregate, sampled_task_ids_sha256: 'invalid' } }] }, id), /aggregate is invalid/);
});

test('older saved decisions require a complete ordered page and exact cursor', () => {
  const events = Array.from({ length: 100 }, (_, index) => ({ id: index + 2, kind: 'approved', created: index + 2, evidence_sha256: digest }));
  const page = { proposal_id: id, truncated: true, older_cursor: 2,
    historical_baseline_recorded: true, events };
  assert.equal(parseWorkforceProposalHistory(page, id).older_cursor, 2);
  assert.throws(() => parseWorkforceProposalHistory({ ...page, older_cursor: 3 }, id), /cursor is invalid/);
  assert.throws(() => parseWorkforceProposalHistory({ ...page, events: [...events.slice(0, 99), events[98]] }, id), /cursor is invalid/);
});

test('preserves only valid ordered trial tradeoffs and rollback revisions', () => {
  const base = { proposal_id: id, truncated: false, older_cursor: null, historical_baseline_recorded: true,
    events: [{ id: 1, kind: 'approved', created: 10, evidence_sha256: digest,
      trial_review_sha256: digest, trial_tradeoff_acknowledgements: ['quality', 'tokens'] },
    { id: 2, kind: 'rolled_back', created: 20, applied_revision: digest, restored_revision: digest }] };
  const result = parseWorkforceProposalHistory(base, id);
  assert.deepEqual(result.events[0].trial_tradeoff_acknowledgements, ['quality', 'tokens']);
  assert.equal(result.events[1].restored_revision, digest);
  for (const acknowledgements of [[], ['tokens', 'quality'], ['quality', 'quality'], ['unknown']]) {
    assert.throws(() => parseWorkforceProposalHistory({ ...base, events: [
      { ...base.events[0], trial_tradeoff_acknowledgements: acknowledgements }] }, id), /event is invalid/);
  }
  const { trial_review_sha256, ...unbound } = base.events[0];
  assert.throws(() => parseWorkforceProposalHistory({ ...base, events: [unbound] }, id), /event is invalid/);
});
