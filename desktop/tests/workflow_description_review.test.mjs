import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/workflow-description-review.ts', import.meta.url)), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { reviewDescriptionDraft, useReviewedDescriptionDraft } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);

const instructions = '1. Review the brief\n- Draft a status update';
const draft = { name: 'Instruction workflow draft', definition: { nodes: [
  { id: 'step-1', action: 'agent', payload: { prompt: 'Review the brief' }, depends_on: [] },
  { id: 'step-2', action: 'agent', payload: { prompt: 'Draft a status update' }, depends_on: ['step-1'] },
] } };

test('reviews exact sequential backend mapping before editor replacement', () => {
  const review = reviewDescriptionDraft(instructions, draft);
  assert.deepEqual(review.definition.nodes.map((node) => node.payload.prompt), ['Review the brief', 'Draft a status update']);
  assert.deepEqual(useReviewedDescriptionDraft(review, instructions), review);
  assert.throws(() => useReviewedDescriptionDraft(review, instructions + '\n3. Send it'), /changed/);
});

test('rejects added capabilities, reordered dependencies and altered prompts', () => {
  assert.throws(() => reviewDescriptionDraft(instructions, { ...draft, definition: { nodes: [draft.definition.nodes[0], { ...draft.definition.nodes[1], action: 'integration' }] } }), /invalid/);
  assert.throws(() => reviewDescriptionDraft(instructions, { ...draft, definition: { nodes: [draft.definition.nodes[0], { ...draft.definition.nodes[1], depends_on: [] }] } }), /invalid/);
  assert.throws(() => reviewDescriptionDraft(instructions, { ...draft, definition: { nodes: [draft.definition.nodes[0], { ...draft.definition.nodes[1], payload: { prompt: 'Run a tool' } }] } }), /invalid/);
  assert.throws(() => reviewDescriptionDraft(instructions, { ...draft, execute: true }), /invalid/);
});
