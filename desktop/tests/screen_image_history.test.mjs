import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/screen-image-history.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { ScreenImageHistory } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);
const image = (name, width) => ({ blob: new Blob([name]), url: name, width, height: 10 });

test('restores the exact original after repeated crops and releases only replaced previews', async () => {
  const revoked = [];
  const history = new ScreenImageHistory((url) => revoked.push(url));
  const original = image('original', 100);
  const firstCrop = image('crop-1', 60);
  history.acceptCrop(original);
  history.acceptCrop(firstCrop);
  assert.equal(history.canRestore, true);
  assert.deepEqual(revoked, ['crop-1']);
  const restored = history.restore('crop-2');
  assert.equal(restored, original);
  assert.equal(await restored.blob.text(), 'original');
  assert.deepEqual(revoked, ['crop-1', 'crop-2']);
  assert.equal(history.canRestore, false);
  history.clear(restored.url);
  assert.deepEqual(revoked, ['crop-1', 'crop-2', 'original']);
});

test('clearing or replacing a review revokes both current and retained original URLs once', () => {
  const revoked = [];
  const history = new ScreenImageHistory((url) => revoked.push(url));
  history.acceptCrop(image('original', 100));
  history.clear('crop');
  assert.deepEqual(revoked, ['crop', 'original']);
  assert.equal(history.restore(''), null);
  assert.equal(history.canRestore, false);
});

test('discarding the retained original preserves the reviewed image and cannot restore it', () => {
  const revoked = [];
  const history = new ScreenImageHistory((url) => revoked.push(url));
  history.acceptCrop(image('unredacted-source', 100));
  assert.equal(history.discardOriginal('redacted-review'), true);
  assert.deepEqual(revoked, ['unredacted-source']);
  assert.equal(history.canRestore, false);
  assert.equal(history.restore('redacted-review'), null);
  assert.equal(history.discardOriginal('redacted-review'), false);
  history.acceptCrop(image('redacted-review', 60));
  assert.equal(history.canRestore, false);
  assert.deepEqual(revoked, ['unredacted-source', 'redacted-review']);
  history.clear('new-crop');
  assert.deepEqual(revoked, ['unredacted-source', 'redacted-review', 'new-crop']);
  history.acceptCrop(image('new-source', 100));
  assert.equal(history.canRestore, true);
});

test('discarding a shared current URL never revokes the displayed image', () => {
  const revoked = [];
  const history = new ScreenImageHistory((url) => revoked.push(url));
  history.acceptCrop(image('shared-url', 100));
  assert.equal(history.discardOriginal('shared-url'), true);
  assert.deepEqual(revoked, []);
  history.clear('shared-url');
  assert.deepEqual(revoked, ['shared-url']);
});
