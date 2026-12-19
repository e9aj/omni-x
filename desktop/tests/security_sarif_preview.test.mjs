import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/security-sarif-preview.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseSecuritySarifPreview } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

const preview = { target: 'workspace://current', sha256: 'a'.repeat(64), results_seen: 4, findings_imported: 2,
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
    { ...response, execution: 'scanner_executed' },
  ]) assert.throws(() => parseSecuritySarifPreview(invalid, 'workspace://current'), /invalid/);
});
