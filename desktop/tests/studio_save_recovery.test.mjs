import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/studio-save-recovery.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { studioNoteDigest, studioDestinationAvailable, exactStudioNoteReadback } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('uncertain Studio create locks exact destination and retains only a digest', async () => {
  const content = '# Reviewed artefact\n\nLocal text';
  const note = { path: 'studio/review.md', content_sha256: await studioNoteDigest(content) };
  assert.equal(studioDestinationAvailable(note.path, [note]), false);
  assert.equal(studioDestinationAvailable('studio/other.md', [note]), true);
  assert.equal(JSON.stringify(note).includes('Local text'), false);
  assert.equal(await exactStudioNoteReadback(note, { path: note.path, content }), true);
  assert.equal(await exactStudioNoteReadback(note, { path: note.path, content: content + ' changed' }), false);
  assert.equal(await exactStudioNoteReadback(note, { path: 'studio/other.md', content }), false);
  assert.equal(await exactStudioNoteReadback(note, null), false);
});

test('Studio recovery respects the bounded lock and hash limits', async () => {
  const uncertain = Array.from({ length: 5 }, (_, index) => ({ path: `studio/${index}.md`, content_sha256: 'a'.repeat(64) }));
  assert.equal(studioDestinationAvailable('studio/new.md', uncertain), false);
  await assert.rejects(() => studioNoteDigest('x'.repeat(100_001)), /hashing is unavailable/);
});
