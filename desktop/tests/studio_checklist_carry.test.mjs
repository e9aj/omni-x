import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

async function moduleUrl(name) {
  const source = await readFile(new URL(`../src/${name}.ts`, import.meta.url), 'utf8');
  let javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  for (const match of [...javascript.matchAll(/from "\.\/([^"]+)"/g)]) {
    javascript = javascript.replace(match[0], `from "${await moduleUrl(match[1])}"`);
  }
  return `data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`;
}
const { previewStudioChecklist } = await import(await moduleUrl('studio-checklist'));
const { readStudioChecklistImport } = await import(await moduleUrl('studio-checklist-import'));
const { reviewChecklistCarry, applyReviewedChecklistCarry } = await import(await moduleUrl('studio-checklist-carry'));

function file(text) {
  const bytes = new TextEncoder().encode(text);
  return { name: 'previous.md', size: bytes.length, arrayBuffer: async () => bytes.buffer };
}
const old = { title: 'Release', items: [
  { text: 'Review', done: true }, { text: 'Duplicate', done: true }, { text: 'Duplicate', done: true },
  { text: 'Test', done: false }, { text: 'Ship', done: true },
] };
const target = { title: 'Release', items: [
  { text: 'Test', done: false }, { text: 'Review', done: false }, { text: 'Duplicate', done: false },
  { text: 'Ship', done: true }, { text: 'New item', done: false },
] };
async function fixture() {
  const source = file(previewStudioChecklist(old.title, old.items).text);
  return { source, review: reviewChecklistCarry(await readStudioChecklistImport(source), target) };
}

test('only unique completed source items match incomplete current items and selection changes only completion', async () => {
  const { source, review } = await fixture();
  assert.deepEqual(review.matches, [{ targetIndex: 1, sourceIndex: 0, text: 'Review' }]);
  const result = await applyReviewedChecklistCarry(review, [1], source, () => target, () => true);
  assert.deepEqual(result.items.map(item => item.done), [false, true, false, true, false]);
  assert.deepEqual(result.items.map(item => item.text), target.items.map(item => item.text));
  assert.equal(target.items[1].done, false);
});

test('rejects changed source, current controls, invalid selections and inactive review', async () => {
  const { source, review } = await fixture();
  const run = (indices, input = source, controls = target, active = true) =>
    applyReviewedChecklistCarry(review, indices, input, () => controls, () => active);
  await assert.rejects(run([1], file(previewStudioChecklist(old.title, old.items.map(item => ({ ...item, done: false }))).text)), /changed/);
  await assert.rejects(run([1], source, { ...target, title: 'Changed' }), /titles must match/);
  await assert.rejects(run([1], source, { ...target, items: [...target.items].reverse() }), /changed/);
  await assert.rejects(run([2]), /Select only/);
  await assert.rejects(run([1, 1]), /Select only/);
  await assert.rejects(run([], source), /Select only/);
  await assert.rejects(run([1], source, target, false), /no longer active/);
});

test('checks current permission and target again after asynchronous file reading', async () => {
  const { source, review } = await fixture();
  let active = true;
  const delayed = { ...source, arrayBuffer: async () => { active = false; return source.arrayBuffer(); } };
  await assert.rejects(applyReviewedChecklistCarry(review, [1], delayed, () => target, () => active), /no longer active/);
  let current = target;
  const changed = { ...source, arrayBuffer: async () => { current = { ...target, items: [...target.items].reverse() }; return source.arrayBuffer(); } };
  await assert.rejects(applyReviewedChecklistCarry(review, [1], changed, () => current, () => true), /changed/);
});

test('requires the same title and excludes duplicate current labels', async () => {
  const { source } = await fixture();
  const imported = await readStudioChecklistImport(source);
  assert.throws(() => reviewChecklistCarry(imported, { ...target, title: 'Other' }), /titles must match/);
  const duplicate = { ...target, items: [...target.items, { text: 'Review', done: false }] };
  assert.deepEqual(reviewChecklistCarry(imported, duplicate).matches, []);
  assert.throws(() => reviewChecklistCarry({ ...imported, title: 'Tampered' }, target), /changed/);
});
