import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';
const source = await readFile(new URL('../src/model-route-preview.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseModelRoutePreview } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));

test('routing preview accepts only bounded read-only policy and evidence', () => {
  const route = { provider: 'omniroute', model: 'm1', policy: 'local_policy_allows', probe: null };
  const preview = { read_only: true, mode: 'FREE', truncated: false, routes: [route], tool_routes: [{ ...route, tool_probe: 'verified' }] };
  assert.deepEqual(parseModelRoutePreview(preview), preview);
  for (const invalid of [{ ...preview, read_only: false }, { ...preview, routes: Array(6).fill(route) },
    { ...preview, routes: [{ ...route, policy: 'unknown' }] }, { ...preview, routes: [{ ...route, model: 'bad\nid' }] },
    { ...preview, routes: [{ ...route, probe: { available: true, tool_verified: false, successes: -1 } }] },
    { ...preview, tool_routes: [{ ...route, tool_probe: 'invented' }] }, { ...preview, tool_routes: Array(6).fill(route) },
    { ...preview, tool_routes: undefined }]) {
    assert.throws(() => parseModelRoutePreview(invalid));
  }
});
