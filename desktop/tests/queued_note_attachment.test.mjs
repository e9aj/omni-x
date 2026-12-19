import assert from 'node:assert/strict';
import { createHash, webcrypto } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

globalThis.crypto ??= webcrypto;
const source = await readFile(fileURLToPath(new URL('../src/queued-note-attachment.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { queuedNoteDraft, verifyQueuedNoteAttachment } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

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
