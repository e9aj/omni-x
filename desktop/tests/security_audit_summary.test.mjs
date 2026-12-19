import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/security-audit-summary.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { securityAuditSummary } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('audit history shows only fixed event labels and never entered evidence', () => {
  assert.equal(securityAuditSummary('finding_remediation_updated'), 'Remediation plan updated');
  assert.equal(securityAuditSummary('closure_acknowledged'), 'Closure counts acknowledged');
  assert.equal(securityAuditSummary('draft_authorised'), 'Owner authorised unchanged draft scope');
  assert.equal(securityAuditSummary('finding_risk_reviewed'), 'Owner risk review renewed');
  assert.equal(securityAuditSummary('finding_reopened'), 'Owner reopened finding for review');
  assert.equal(securityAuditSummary('dependency_review_completed'), 'Local requirements review recorded');
  assert.equal(securityAuditSummary('private note: password=secret'), 'Assessment activity recorded');
  assert.equal(securityAuditSummary({ detail: 'private' }), 'Assessment activity recorded');
  assert.equal(securityAuditSummary('__proto__'), 'Assessment activity recorded');
});
