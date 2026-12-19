import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/security-review-compare.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseSecurityDirectoryReviewComparison, parseSecurityReviewComparison } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

const comparison = {
  path: 'src/fixture.py', rule_set: 'omnix-python-secret-candidates-v1',
  baseline_sha256: 'a'.repeat(64), current_sha256: 'a'.repeat(64),
  baseline_candidate_count: 1, current_candidate_count: 1, status: 'unchanged',
  finding_states_changed: false, provenance: 'bounded_read_only_local_comparison_not_fix_verification',
};
const response = { comparison, execution: 'bounded_read_only_local_python_comparison_no_code_or_network_execution' };

test('accepts exact reviewed metadata for the selected local file', () => {
  assert.deepEqual(parseSecurityReviewComparison(response, 'src\\fixture.py', 'secret'), comparison);
  const changed = { ...comparison, current_sha256: 'b'.repeat(64), current_candidate_count: 0, status: 'changed_requires_owner_review' };
  assert.deepEqual(parseSecurityReviewComparison({ ...response, comparison: changed }, 'src/fixture.py', 'secret'), changed);
});

test('rejects spoofed outcome, wrong scope and unexpected raw content', () => {
  for (const invalid of [
    { ...response, comparison: { ...comparison, status: 'changed_requires_owner_review' } },
    { ...response, comparison: { ...comparison, path: 'src/other.py' } },
    { ...response, comparison: { ...comparison, rule_set: 'omnix-python-patterns-v2' } },
    { ...response, comparison: { ...comparison, source: 'synthetic-private-marker' } },
    { ...response, comparison: { ...comparison, finding_states_changed: true } },
  ]) assert.throws(() => parseSecurityReviewComparison(invalid, 'src/fixture.py', 'secret'), /invalid/);
});

const directoryComparison = {
  ...comparison, path: 'src/**/*.py', rule_set: 'omnix-python-patterns-v2',
  baseline_files_scanned: 2, current_files_scanned: 2,
  baseline_skipped_files: 0, current_skipped_files: 0,
  baseline_traversal_truncated: false, current_traversal_truncated: false,
};
const directoryResponse = { comparison: directoryComparison, execution: 'bounded_read_only_local_python_directory_comparison_no_code_or_network_execution' };

test('accepts an exact complete directory comparison and marks partial coverage', () => {
  assert.deepEqual(parseSecurityDirectoryReviewComparison(directoryResponse, 'src', 'source'), directoryComparison);
  const partial = { ...directoryComparison, current_skipped_files: 1, status: 'partial_requires_owner_review' };
  assert.deepEqual(parseSecurityDirectoryReviewComparison({ ...directoryResponse, comparison: partial }, 'src', 'source'), partial);
});

test('rejects misleading directory coverage and unrecognised fields', () => {
  for (const invalid of [
    { ...directoryComparison, current_skipped_files: 1 },
    { ...directoryComparison, path: 'other/**/*.py' },
    { ...directoryComparison, baseline_files_scanned: 0 },
    { ...directoryComparison, current_traversal_truncated: true },
    { ...directoryComparison, source: 'private-marker' },
  ]) assert.throws(() => parseSecurityDirectoryReviewComparison({ ...directoryResponse, comparison: invalid }, 'src', 'source'), /invalid/);
});

test('accepts current source rule set and validates per-rule counts for both scopes', () => {
  const rule_deltas = [
    { rule_id: 'python.dynamic-evaluation', baseline: 1, current: 0 },
    { rule_id: 'python.weak-digest', baseline: 0, current: 1 },
  ];
  const file = { ...comparison, rule_set: 'omnix-python-patterns-v3', rule_deltas };
  assert.deepEqual(parseSecurityReviewComparison({ ...response, comparison: file }, 'src/fixture.py', 'source'), file);
  const directory = { ...directoryComparison, rule_set: 'omnix-python-patterns-v3', rule_deltas };
  assert.deepEqual(parseSecurityDirectoryReviewComparison({ ...directoryResponse, comparison: directory }, 'src', 'source'), directory);
  for (const invalid of [
    [], [rule_deltas[0], rule_deltas[0]],
    [{ rule_id: 'python.untrusted', baseline: 1, current: 1 }],
    [{ rule_id: 'python.dynamic-evaluation', baseline: 1, current: -1 }],
    [{ rule_id: 'python.dynamic-evaluation', baseline: 1, current: 1, source: 'private' }],
  ]) assert.throws(() => parseSecurityReviewComparison({ ...response, comparison: { ...file, rule_deltas: invalid } }, 'src/fixture.py', 'source'), /invalid/);
  assert.deepEqual(parseSecurityReviewComparison({ ...response, comparison: { ...file, rule_deltas: null } }, 'src/fixture.py', 'source').rule_deltas, null);
});
