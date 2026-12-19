import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/security-sarif-preview.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseSecuritySarifComparison, parseSecuritySarifPreview } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

const preview = { target: 'workspace://current', sha256: 'a'.repeat(64), results_seen: 4, findings_imported: 2,
  import_status: 'available',
  provenance: 'unverified_external_report_no_scanner_execution' };
const response = { preview, execution: 'read_only_report_parse_no_scanner_or_target_contact' };

test('accepts bounded exact-target SARIF preview metadata', () => {
  assert.deepEqual(parseSecuritySarifPreview(response, 'workspace://current'), preview);
});

test('rejects unreviewed target, raw report content and fabricated counts', () => {
  for (const invalid of [
    { ...response, preview: { ...preview, target: 'https://outside.example' } },
    { ...response, preview: { ...preview, raw_report: 'synthetic-private-marker' } },
    { ...response, preview: { ...preview, findings_imported: 5 } },
    { ...response, preview: { ...preview, sha256: 'not-a-digest' } },
    { ...response, preview: { ...preview, import_status: ['available'] } },
    { ...response, preview: { ...preview, import_status: 'unknown' } },
    { ...response, execution: 'scanner_executed' },
  ]) assert.throws(() => parseSecuritySarifPreview(invalid, 'workspace://current'), /invalid/);
});

const comparison = { target: 'workspace://current', baseline_sha256: 'a'.repeat(64), current_sha256: 'a'.repeat(64),
  baseline_results_seen: 4, current_results_seen: 4, baseline_findings_imported: 2,
  current_findings_if_imported: 2, status: 'unchanged', findings_changed: false,
  provenance: 'unverified_external_report_read_only_comparison' };
const compared = { comparison, execution: 'read_only_saved_report_comparison_no_scanner_or_target_contact' };

test('requires an exact saved-report comparison with no findings mutation', () => {
  assert.deepEqual(parseSecuritySarifComparison(compared, 'workspace://current'), comparison);
  const changed = { ...comparison, current_sha256: 'b'.repeat(64), status: 'changed_requires_owner_review' };
  assert.deepEqual(parseSecuritySarifComparison({ ...compared, comparison: changed }, 'workspace://current'), changed);
  for (const bad of [
    { ...comparison, current_sha256: 'b'.repeat(64) },
    { ...comparison, target: 'https://outside.example' },
    { ...comparison, findings_changed: true },
    { ...comparison, raw_report: 'private' },
  ]) assert.throws(() => parseSecuritySarifComparison({ ...compared, comparison: bad }, 'workspace://current'), /invalid/);
});
