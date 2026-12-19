import assert from 'node:assert/strict';
import { createHash, webcrypto } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

globalThis.crypto ??= webcrypto;
const source = await readFile(fileURLToPath(new URL('../src/queued-note-attachment.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { queuedNoteDraft, verifyQueuedNoteAttachment, queuedNoteReferences, sameQueuedAttachment, readQueuedNoteDraft } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('queued Brain note uses exact UTF-8 digest and text in an explicitly reviewed draft', async () => {
  const content = '# Local note\nCafé evidence\n';
  const attachment = { path: 'project/review.md', sha256: createHash('sha256').update(content).digest('hex'), bytes: Buffer.byteLength(content) };
  assert.equal(await verifyQueuedNoteAttachment(attachment, content), true);
  assert.equal(await verifyQueuedNoteAttachment(attachment, content + 'changed'), false);
  assert.equal(await verifyQueuedNoteAttachment({ ...attachment, sha256: '0'.repeat(64) }, content), false);
  assert.equal(await verifyQueuedNoteAttachment({ ...attachment, bytes: attachment.bytes - 1 }, content), false);
  const draft = queuedNoteDraft('Summarise the reviewed note', attachment, content);
  assert.match(draft, /Owner-selected Brain note "project\/review\.md"/);
  assert.match(draft, /Café evidence/);
});

test('bundle review preserves selection order and rejects a changed or missing later note', async () => {
  const contents = new Map([['one.md', 'Café'], ['two.md', 'Second note']]);
  const ref = (path) => ({ path, sha256: createHash('sha256').update(contents.get(path)).digest('hex'), bytes: Buffer.byteLength(contents.get(path)) });
  const bundle = { version: 2, notes: [ref('two.md'), ref('one.md')] };
  const read = async (path) => ({ path, content: contents.get(path) });
  const draft = await readQueuedNoteDraft('Review both', bundle, read);
  assert.ok(draft.indexOf('two.md') < draft.indexOf('one.md'));
  assert.match(draft, /Café/);
  assert.equal(sameQueuedAttachment(bundle, { version: 2, notes: [...bundle.notes].reverse() }), false);
  assert.equal(sameQueuedAttachment(bundle, structuredClone(bundle)), true);
  contents.set('one.md', 'Changed');
  await assert.rejects(readQueuedNoteDraft('Review both', bundle, read), /changed|unavailable/);
  await assert.rejects(readQueuedNoteDraft('Review both', bundle, async () => null), /changed|unavailable/);
  assert.throws(() => queuedNoteReferences({ version: 2, notes: [bundle.notes[0], bundle.notes[0]] }));
  assert.throws(() => queuedNoteReferences({ version: 2, notes: bundle.notes.map((note) => ({ ...note, bytes: 4001 })) }));
  assert.throws(() => queuedNoteReferences({ version: 2, notes: [bundle.notes[0], { ...bundle.notes[1], bytes: 4000 }], extra: true }));
});
