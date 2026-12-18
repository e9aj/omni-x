// Reproducible parse-only proxy for initial JavaScript work. This does not
// measure WebView creation, backend readiness, rendering or accessible input.
import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { performance } from "node:perf_hooks";
import { SourceTextModule } from "node:vm";

const [path] = process.argv.slice(2);
if (!path) {
  process.stderr.write("Usage: node --experimental-vm-modules scripts/benchmark_frontend_parse.mjs <bundle.js>\n");
  process.exit(2);
}
const source = readFileSync(path, "utf8");
const measure = () => {
  const start = performance.now();
  new SourceTextModule(source);
  return performance.now() - start;
};
for (let index = 0; index < 5; index++) measure();
const samples = Array.from({ length: 50 }, measure).sort((a, b) => a - b);
const median = (samples[24] + samples[25]) / 2;
process.stdout.write(JSON.stringify({
  node: process.version,
  bundle: path,
  bytes: Buffer.byteLength(source),
  gzip_bytes: gzipSync(source).length,
  parse_median_ms: Number(median.toFixed(3)),
  parse_p10_ms: Number(samples[4].toFixed(3)),
  parse_p90_ms: Number(samples[44].toFixed(3)),
  samples: samples.length,
}, null, 2) + "\n");
