import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { performance } from "node:perf_hooks";
import ts from "typescript";

const source = readFileSync(new URL("../src/brain-canvas-layout.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { resolveBrainCanvasLinks } = await import(`data:text/javascript;base64,${Buffer.from(js).toString("base64")}`);
// Use the maximum accepted canvas size and deterministic links. No user data is read.
const nodes = Array.from({ length: 1000 }, (_, i) => ({ id: String(i), path: `note-${i}`, x: i, y: i }));
const canvas = { nodes, edges: Array.from({ length: 3000 }, (_, i) => ({
  source: nodes[i % nodes.length].path, target: nodes[(i * 37 + 11) % nodes.length].path,
})), viewport: { x: 0, y: 0, zoom: 1 } };
function previous(value) {
  return value.edges.flatMap(edge => {
    const source = value.nodes.find(node => node.path === edge.source);
    const target = value.nodes.find(node => node.path === edge.target);
    return source && target ? [{ edge, source, target }] : [];
  });
}
assert.deepEqual(resolveBrainCanvasLinks(canvas), previous(canvas));
function measure(fn) {
  const samples = Array.from({ length: 20 }, () => { const start = performance.now(); fn(canvas); return performance.now() - start; }).sort((a, b) => a - b);
  return { median_ms: (samples[9] + samples[10]) / 2, min_ms: samples[0], max_ms: samples[19] };
}
console.log(JSON.stringify({ nodes: nodes.length, edges: canvas.edges.length, samples: 20,
  previous: measure(previous), indexed: measure(resolveBrainCanvasLinks), scope: "Local synthetic link resolution only; excludes rendering." }, null, 2));
