import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/security-bandit-preview.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { requireBanditPreview } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const preview = { target: 'workspace://current', sha256: 'a'.repeat(64), results_seen: 1, findings_imported: 1,
  import_status: 'available',
  provenance: 'unverified_external_report_no_scanner_execution' };
const response = { preview, execution: 'read_only_report_parse_no_scanner_or_target_contact' };
test('requires exact bounded unverified Bandit preview metadata', () => {
  assert.deepEqual(requireBanditPreview(response, preview.target), preview);
  for (const invalid of [{ target: 'https://outside.example' }, { results_seen: 201 }, { findings_imported: 0 },
    { provenance: 'verified' }, { code: 'private' }, { sha256: 'invalid' }, { import_status: 'unknown' },
    { import_status: ['available'] }, { import_status: undefined }]) {
    assert.throws(() => requireBanditPreview({ ...response, preview: { ...preview, ...invalid } }, preview.target));
  }
});
