import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';

async function moduleUrl(name, replacements = {}) {
  const source = await readFile(new URL(`../src/${name}.ts`, import.meta.url), 'utf8');
  let script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  for (const [specifier, url] of Object.entries(replacements)) {
    const base = specifier.replace(/\.ts$/, '');
    for (const name of [base, `${base}.ts`]) script = script.replaceAll(JSON.stringify(name), JSON.stringify(url));
  }
  return `data:text/javascript;base64,${Buffer.from(script).toString('base64')}`;
}
const redaction = await moduleUrl('screen-redaction');
const scan = await moduleUrl('screen-sensitive-scan', { './screen-redaction': redaction });
const checkpoint = await moduleUrl('screen-text-checkpoint', { './screen-sensitive-scan.ts': scan });
const comparison = await moduleUrl('screen-text-comparison');
const { compareScreenText } = await import(comparison);
const { prepareCheckpointChanges: prepare, confirmCheckpointChanges: confirm } = await import(await moduleUrl('screen-checkpoint-comparison', {
  './screen-text-comparison': comparison, './screen-text-checkpoint': checkpoint,
}));

test('selected changes are exact, omit other lines and become stale when either snapshot changes', () => {
  const baseline = 'one\nold'; const current = 'one\nnew\nother';
  const review = compareScreenText(baseline, current);
  const index = review.changes.findIndex((change) => change.text === 'new');
  const selection = prepare(review, baseline, current, [index]);
  assert.match(selection.report, /Current line 2: new/);
  assert.doesNotMatch(selection.report, /Current line 3: other|Baseline line 2: old/);
  assert.equal(confirm(selection, review, baseline, current, [index]), true);
  assert.equal(confirm(selection, review, baseline + '!', current, [index]), false);
  assert.equal(confirm(selection, review, baseline, current + '!', [index]), false);
  assert.equal(confirm({ ...selection, report: 'forged' }, review, baseline, current, [index]), false);
  assert.throws(() => prepare(review, baseline, current + '!', [index]), /changed/);
});

test('known private values cannot be staged, while unrelated selected changes remain usable', () => {
  const baseline = 'old'; const current = 'password=example\npublic change';
  const review = compareScreenText(baseline, current);
  const privateIndex = review.changes.findIndex((change) => change.text === 'password=example');
  const publicIndex = review.changes.findIndex((change) => change.text === 'public change');
  assert.throws(() => prepare(review, baseline, current, [privateIndex]), /private/);
  assert.match(prepare(review, baseline, current, [publicIndex]).report, /public change/);
});
