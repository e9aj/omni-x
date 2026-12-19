import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/migration-recovery.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { migrationReviewAllowed, reconcileMigrationReinspection } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const first = 'a'.repeat(64);
const changed = 'b'.repeat(64);

test('suspends reviewed imports after a failed read and resumes only the exact source', () => {
  assert.equal(migrationReviewAllowed(first, true, first), true);
  assert.equal(migrationReviewAllowed(first, false, first), false);
  assert.equal(migrationReviewAllowed(first, true, changed), false);
  assert.equal(migrationReviewAllowed('', true, ''), false);
  assert.deepEqual(reconcileMigrationReinspection(first, first, 'later@200', ['later@200', 'last@201']),
    { retainReviews: true, selection: 'later@200' });
  assert.deepEqual(reconcileMigrationReinspection(first, changed, 'later@200', ['new@200']),
    { retainReviews: false, selection: 'new@200' });
  assert.deepEqual(reconcileMigrationReinspection(first, first, 'missing@200', ['later@200']),
    { retainReviews: true, selection: 'later@200' });
  assert.throws(() => reconcileMigrationReinspection(first, 'invalid', 'later@200', []), /invalid/);
});
