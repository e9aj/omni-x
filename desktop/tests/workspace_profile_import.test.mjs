import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/workspace-profile-import.ts', import.meta.url)), 'utf8');
const options = { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } };
const exportSource = await readFile(fileURLToPath(new URL('../src/workspace-profile-export.ts', import.meta.url)), 'utf8');
const exportModule = ts.transpileModule(exportSource, options).outputText;
const exportUrl = `data:text/javascript;base64,${Buffer.from(exportModule).toString('base64')}`;
const compiled = ts.transpileModule(source, options).outputText;
assert.ok(compiled.includes('"./workspace-profile-export.ts"'));
const javascript = compiled.replace('"./workspace-profile-export.ts"', JSON.stringify(exportUrl));
const { exportableWorkspaceProfile, reviewWorkspaceProfileImport, confirmWorkspaceProfileImport } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

const appearance = { theme: 'dark', density: 'comfortable', fontSize: 14, sidebarWidth: 296, contextWidth: 428, contextVisible: true, reducedMotion: false, accent: 'silver' };
const portable = { version: 1, name: 'Portable workspace', appearance, sidebarCollapsed: true, communication: 'concise', reasoning: 'low' };

test('exports only portable preferences and requires an exact reviewed source before create-only import', () => {
  const exported = exportableWorkspaceProfile({ ...portable, appearance: { ...appearance, legacyPath: 'private-path' }, provider: 'paid-provider', model: 'paid-model', workforceId: 'private-team', brainNotePath: 'private.md' });
  assert.deepEqual(exported, portable);
  const raw = JSON.stringify(exported);
  const review = reviewWorkspaceProfileImport(raw, ['Existing'], 1);
  assert.deepEqual(review.profile, portable);
  assert.deepEqual(confirmWorkspaceProfileImport(review, raw, ['Existing'], 1), portable);
  assert.throws(() => confirmWorkspaceProfileImport(review, `${raw}\n`, ['Existing'], 1), /changed after review/);
  assert.throws(() => confirmWorkspaceProfileImport(review, raw, ['Existing', 'portable WORKSPACE'], 2), /already exists/);
  assert.throws(() => confirmWorkspaceProfileImport(review, raw, [], 12), /up to 12/);
});

test('rejects unauthorised runtime fields and invalid appearance before preview', () => {
  assert.throws(() => reviewWorkspaceProfileImport(JSON.stringify({ ...portable, provider: 'hidden' }), [], 0), /unsupported fields/);
  assert.throws(() => reviewWorkspaceProfileImport(JSON.stringify({ ...portable, appearance: { ...appearance, fontSize: 40 } }), [], 0), /outside supported limits/);
  assert.throws(() => reviewWorkspaceProfileImport('x'.repeat(65_537), [], 0), /64 KB/);
  assert.throws(() => reviewWorkspaceProfileImport(JSON.stringify(portable), ['PORTABLE WORKSPACE'], 1), /already exists/);
});
