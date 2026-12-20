import assert from 'node:assert/strict';
import test from 'node:test';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';

async function moduleUrl(name, replacements = {}) {
  const source = await readFile(new URL(`../src/${name}.ts`, import.meta.url), 'utf8');
  let javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  for (const [specifier, url] of Object.entries(replacements)) {
    const base = specifier.replace(/\.ts$/, '');
    for (const name of [base, `${base}.ts`]) javascript = javascript.replaceAll(JSON.stringify(name), JSON.stringify(url));
  }
  return `data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`;
}
const redaction = await moduleUrl('screen-redaction');
const scan = await moduleUrl('screen-sensitive-scan', { './screen-redaction': redaction });
const { createScreenTextCheckpoint, readScreenTextCheckpoint, renderRecoveredScreenText, SCREEN_CHECKPOINT_MAX_BYTES } =
  await import(await moduleUrl('screen-text-checkpoint', { './screen-sensitive-scan.ts': scan }));

const encode = (value) => new TextEncoder().encode(JSON.stringify(value));

test('checkpoint preserves exact Unicode text and detects changed content', async () => {
  const checkpoint = await createScreenTextCheckpoint('Reviewed café 📝\nSecond line');
  assert.deepEqual(await readScreenTextCheckpoint(encode(checkpoint)), checkpoint);
  await assert.rejects(readScreenTextCheckpoint(encode({ ...checkpoint, text: checkpoint.text + '!' })), /fingerprint/);
  await assert.rejects(readScreenTextCheckpoint(encode({ ...checkpoint, version: 2 })), /format/);
  await assert.rejects(readScreenTextCheckpoint(encode({ ...checkpoint, extra: true })), /format/);
});

test('rejects malformed, oversized and deceptive text without producing an export', async () => {
  await assert.rejects(readScreenTextCheckpoint(new Uint8Array(SCREEN_CHECKPOINT_MAX_BYTES + 1)), /size/);
  await assert.rejects(readScreenTextCheckpoint(Uint8Array.of(0xff)), /UTF-8/);
  for (const text of ['', 'x'.repeat(20_001), 'text\u202eother', '\ud800', 'password=example', 'contact@example.org', 'sk-abcdefghijklmnop']) {
    await assert.rejects(createScreenTextCheckpoint(text));
    assert.throws(() => renderRecoveredScreenText(text));
  }
});

test('recovered text is fenced as untrusted reference and cannot close its fence', () => {
  const rendered = renderRecoveredScreenText('hello\n```\n# heading');
  assert.match(rendered, /origin and accuracy are unverified/);
  assert.match(rendered, /````text\nhello\n```\n# heading\n````/);
});

test('an imported checkpoint may be reviewed and redacted before staging', async () => {
  const checkpoint = await createScreenTextCheckpoint('Ordinary text');
  // A file can be edited and rehashed by anyone. A matching digest is no proof of origin.
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode('omnix-screen-text-checkpoint:1\npassword=example'));
  const sha256 = Buffer.from(digest).toString('hex');
  const imported = await readScreenTextCheckpoint(encode({ ...checkpoint, text: 'password=example', sha256 }));
  assert.throws(() => renderRecoveredScreenText(imported.text));
  assert.match(renderRecoveredScreenText('[REDACTED]'), /\[REDACTED\]/);
});
