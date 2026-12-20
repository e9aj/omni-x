import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';
const source = await readFile(new URL('../src/council-routing-review.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { councilModelIds, parseCouncilRoutingPreview } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));

test('model input rejects duplicate, overlong and excessive selections', () => {
  assert.deepEqual(councilModelIds(' m1, m2 '), { models: ['m1', 'm2'], valid: true });
  for (const input of ['m1,m1', '1,2,3,4,5,6', 'x'.repeat(201), 'bad\u0000id']) assert.equal(councilModelIds(input).valid, false);
});

test('preview accepts only bounded read-only routes for the current mode', () => {
  const value = { mode: 'council', selection_basis: 'discovery_and_local_probe_health', read_only: true,
    routes: [{ provider: 'omniroute', model: 'm1', probe: 'untested', probe_evidence: null }] };
  assert.deepEqual(parseCouncilRoutingPreview(value, 'council'), value);
  for (const altered of [{ ...value, read_only: false }, { ...value, mode: 'standard' },
    { ...value, routes: [{ ...value.routes[0], model: 'a,b' }] },
    { ...value, routes: [...value.routes, ...value.routes] }]) {
    assert.throws(() => parseCouncilRoutingPreview(altered, 'council'));
  }
});

test('probe evidence accepts finite non-negative measurements and rejects incomplete or fabricated values', () => {
  const route = { provider: 'omniroute', model: 'm1', probe: 'available',
    probe_evidence: { successes: 3, failures: 1, p95_latency_ms: 42, updated: null } };
  const value = { mode: 'standard', selection_basis: 'selected', read_only: true, routes: [route] };
  assert.deepEqual(parseCouncilRoutingPreview(value, 'standard'), value);
  for (const evidence of [null, {}, { ...route.probe_evidence, failures: -1 },
    { ...route.probe_evidence, p95_latency_ms: Infinity }, { ...route.probe_evidence, successes: '3' }]) {
    assert.throws(() => parseCouncilRoutingPreview({ ...value, routes: [{ ...route, probe_evidence: evidence }] }, 'standard'));
  }
  assert.throws(() => parseCouncilRoutingPreview({ ...value, routes: [{ ...route, probe: 'untested' }] }, 'standard'));
});
