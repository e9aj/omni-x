import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-chat-draft.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { stageScreenChatBlock, removeScreenChatBlock, screenChatDraftMatchesReview } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('reviewed screenshot handoff replaces one exact unsent block after redaction', () => {
  const first = stageScreenChatBlock('Please summarise the visible text.', 'Account 1234');
  assert.match(first.draft, /untrusted reference text/);
  assert.match(first.draft, /Account 1234/);
  const redacted = stageScreenChatBlock(first.draft, 'Account [REDACTED]', first.block);
  assert.equal(redacted.replaced, true);
  assert.match(redacted.draft, /Account \[REDACTED\]/);
  assert.doesNotMatch(redacted.draft, /Account 1234/);
  assert.equal(removeScreenChatBlock(redacted.draft, redacted.block), 'Please summarise the visible text.');
});

test('edited or duplicated old blocks fail closed without changing the draft', () => {
  const first = stageScreenChatBlock('', 'Private local text');
  const edited = first.draft.replace('Private', 'Changed');
  assert.throws(() => stageScreenChatBlock(edited, 'Redacted', first.block), /edited or duplicated/);
  assert.throws(() => removeScreenChatBlock(edited, first.block), /edited or duplicated/);
  assert.throws(() => stageScreenChatBlock(`${first.draft}\n\n${first.block}`, 'Redacted', first.block), /edited or duplicated/);
  assert.equal(removeScreenChatBlock(first.draft, first.block), '');
  assert.equal(removeScreenChatBlock(`Before\n\n${first.block}\n\nAfter`, first.block), 'Before\n\nAfter');
  assert.equal(removeScreenChatBlock(`Before\n\n${first.block}After`, first.block), 'Before\n\nAfter');
});

test('rejects blank, oversized and draft-expanding handoffs', () => {
  assert.throws(() => stageScreenChatBlock('', ' '), /1–20,000/);
  assert.throws(() => stageScreenChatBlock('', 'x'.repeat(20_001)), /1–20,000/);
  assert.throws(() => stageScreenChatBlock('x'.repeat(99_000), 'y'.repeat(2_000)), /100,000-character/);
});

test('sending fails closed after redaction, changed review, or edited draft', () => {
  const first = stageScreenChatBlock('Please summarise.', 'Account 1234');
  assert.equal(screenChatDraftMatchesReview(first.draft, first.block, 'Account 1234'), true);
  assert.equal(screenChatDraftMatchesReview(first.draft, first.block, 'Account [REDACTED]'), false);
  assert.equal(screenChatDraftMatchesReview(first.draft, first.block, 'Different screenshot text'), false);
  assert.equal(screenChatDraftMatchesReview(first.draft, first.block, ''), false);
  assert.equal(screenChatDraftMatchesReview(first.draft.replace('1234', '0000'), first.block, 'Account 1234'), false);
  assert.equal(screenChatDraftMatchesReview('ordinary chat draft', '', ''), true);
  const updated = stageScreenChatBlock(first.draft, 'Account [REDACTED]', first.block);
  assert.equal(screenChatDraftMatchesReview(updated.draft, updated.block, 'Account [REDACTED]'), true);
});
