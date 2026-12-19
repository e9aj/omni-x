import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/queue-draft.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { prepareStoppedTaskFollowUp, requireExactQueuedDraft } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('stopped task revision prepares one fresh bounded queued request', () => {
  assert.equal(prepareStoppedTaskFollowUp('  Revised local request  '), 'Revised local request');
  assert.throws(() => prepareStoppedTaskFollowUp('Already queued', 'saved-id'), /already a saved queued message/);
  assert.throws(() => prepareStoppedTaskFollowUp('   '), /1 to 8000/);
  assert.throws(() => prepareStoppedTaskFollowUp('x'.repeat(8001)), /1 to 8000/);
});

test('queued Chat claim binds exact saved text, including intentional whitespace', () => {
  const queue = [{ id: 'first', content: '  exact saved text  ' }, { id: 'second', content: 'another message' }];
  assert.equal(requireExactQueuedDraft('  exact saved text  ', 'first', queue), '  exact saved text  ');
  for (const [draft, id, current] of [
    ['edited text', 'first', queue],
    ['exact saved text', 'first', queue],
    ['  exact saved text  ', 'second', queue],
    ['  exact saved text  ', 'first', [{ id: 'first', content: 'saved row changed' }]],
    ['  exact saved text  ', 'first', []],
  ]) {
    assert.throws(() => requireExactQueuedDraft(draft, id, current), /nothing was sent/);
  }
});
