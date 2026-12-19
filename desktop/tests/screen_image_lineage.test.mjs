import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/screen-image-lineage.ts', import.meta.url), 'utf8');
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { newScreenImageLineage, recordScreenImageOperation, restoreScreenImageLineage } =
  await import(`data:text/javascript;base64,${Buffer.from(script).toString('base64')}`);

test('image preparation records only local operation counts and resets on original restore', () => {
  const initial = newScreenImageLineage('file');
  const cropped = recordScreenImageOperation(initial, { kind: 'crop' });
  const redacted = recordScreenImageOperation(cropped, { kind: 'redact', regions: 3 });
  const resized = recordScreenImageOperation(redacted, { kind: 'resize' });
  assert.deepEqual(initial, { source: 'file', crops: 0, redactions: 0, redactedRegions: 0, resizes: 0 });
  assert.deepEqual(resized, { source: 'file', crops: 1, redactions: 1, redactedRegions: 3, resizes: 1 });
  assert.deepEqual(restoreScreenImageLineage(resized), initial);
  assert.deepEqual(newScreenImageLineage('clipboard'), { ...initial, source: 'clipboard' });
  assert.equal(recordScreenImageOperation(null, { kind: 'crop' }), null);
  assert.equal(restoreScreenImageLineage(null), null);
});

test('invalid sources and redaction counts cannot produce a misleading history', () => {
  assert.throws(() => newScreenImageLineage('/private/path.png'));
  const lineage = newScreenImageLineage('clipboard');
  for (const regions of [0, 9, -1, 1.5, NaN]) {
    assert.throws(() => recordScreenImageOperation(lineage, { kind: 'redact', regions }));
  }
  assert.throws(() => recordScreenImageOperation(lineage, { kind: 'unknown' }));
  assert.deepEqual(Object.keys(lineage).sort(), ['crops', 'redactedRegions', 'redactions', 'resizes', 'source']);
});
