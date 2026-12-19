import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/skill-file-review.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { reviewLocalSkillFile, confirmLocalSkillFile } = await import(`data:text/javascript,${encodeURIComponent(javascript)}`);

const localDraft = '---\nname: research-notes\ndescription: Review research notes\n---\n\nSummarise the supplied notes.\n';

test('review stages only a bounded instruction-only local skill file', () => {
  const review = reviewLocalSkillFile(localDraft);
  assert.equal(review.name, 'research-notes');
  assert.equal(review.description, 'Review research notes');
  assert.equal(review.instructions, 'Summarise the supplied notes.');
  assert.deepEqual(confirmLocalSkillFile(review, localDraft), review);
  assert.equal(reviewLocalSkillFile(localDraft.replaceAll('\n', '\r\n')).instructions, review.instructions);
  assert.throws(() => confirmLocalSkillFile(review, localDraft.replace('notes.', 'files.')), /changed after review/);
});

test('review rejects capabilities and package metadata that cannot enter the draft flow', () => {
  assert.throws(() => reviewLocalSkillFile(localDraft.replace('---\n\nSummarise', 'permissions: terminal\n---\n\nSummarise')), /instruction-only/);
  assert.throws(() => reviewLocalSkillFile(localDraft.replace('name: research-notes', 'name: ../outside')), /instruction-only/);
  assert.throws(() => reviewLocalSkillFile(localDraft.replace('description: Review research notes', 'description: Review\ncredentials: API_KEY')), /instruction-only/);
});

test('review rejects empty, oversized and invalid draft content', () => {
  assert.throws(() => reviewLocalSkillFile(localDraft.replace('Summarise the supplied notes.', '  ')), /invalid or oversized/);
  assert.throws(() => reviewLocalSkillFile(localDraft.replace('Summarise the supplied notes.', 'x'.repeat(15_001))), /invalid or oversized/);
  assert.throws(() => reviewLocalSkillFile(localDraft + 'x'.repeat(20_000)), /20 KB/);
  assert.throws(() => reviewLocalSkillFile(localDraft.replace('Review research notes', 'Review\u0000research notes')), /instruction-only|invalid or oversized/);
});
