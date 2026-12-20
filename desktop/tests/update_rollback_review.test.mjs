import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const output = await build({ entryPoints: [fileURLToPath(new URL('../src/update-rollback-review.ts', import.meta.url))],
  bundle: true, write: false, format: 'esm', platform: 'node' });
const { requireRollbackCandidate, rollbackReviewRecord } = await import(`data:text/javascript;base64,${Buffer.from(output.outputFiles[0].text).toString('base64')}`);
const fingerprint = 'a'.repeat(64);
const record = (version, digest, key = fingerprint) => ({ fingerprint: key, manifest: {
  schema: 1, product: 'OMNI-X', platform: 'windows-x86_64', version,
  artifact_name: `omnix-${version}.exe`, artifact_size: 128, sha256: digest.repeat(64),
} });
const reference = record('2.0.0', 'b'), candidate = record('1.9.0', 'c');

test('rollback review requires the exact installed version, older distinct bytes and the same pinned key', () => {
  const plan = requireRollbackCandidate(reference, candidate, '2.0.0');
  assert.equal(plan.candidate.sha256, 'c'.repeat(64));
  assert.equal(plan.signing_key_sha256, fingerprint);
  assert.equal(requireRollbackCandidate(reference, candidate, null), null);
  assert.equal(requireRollbackCandidate(reference, candidate, '2.0.1'), null);
  assert.equal(requireRollbackCandidate(reference, record('1.9.0', 'c', 'd'.repeat(64)), '2.0.0'), null);
  assert.equal(requireRollbackCandidate(reference, record('1.9.0', 'b'), '2.0.0'), null);
  assert.equal(requireRollbackCandidate(reference, record('2.1.0', 'c'), '2.0.0'), null);
  assert.equal(requireRollbackCandidate(reference, record('2.0.0', 'c'), '2.0.0'), null);
  assert.equal(requireRollbackCandidate(reference, record('invalid', 'c'), '2.0.0'), null);
});

test('worksheet requires every owner statement and never grants installation or trust', () => {
  const plan = requireRollbackCandidate(reference, candidate, '2.0.0');
  assert.equal(rollbackReviewRecord(plan, { release: true, recovery: false, compatibility: true }), null);
  const worksheet = rollbackReviewRecord(plan, { release: true, recovery: true, compatibility: true });
  assert.equal(worksheet.installation_authorised, false);
  assert.equal(worksheet.trust_settings_changed, false);
  assert.deepEqual(worksheet.owner_attestations, { release_policy_and_revocation: true, data_backup_and_recovery: true, compatibility: true });
});
