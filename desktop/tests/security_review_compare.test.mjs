import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/security-review-compare.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseSecurityReviewComparison } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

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
