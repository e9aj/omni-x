import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { gzipSync } from 'node:zlib';

// Measure the production entry's static import graph. Dynamic imports are
// reported separately because they are loaded when the feature is requested.
const dist = resolve(process.argv[2] ?? 'dist');
const manifest = JSON.parse(readFileSync(resolve(dist, '.vite/manifest.json'), 'utf8'));
const entries = Object.keys(manifest).filter((key) => manifest[key].isEntry);
if (entries.length !== 1) throw new Error('Expected one production entry');
const initial = new Set();
const deferred = new Set();
const visit = (key, files, seen) => {
  if (seen.has(key)) return;
  seen.add(key);
  const item = manifest[key];
  if (!item || typeof item.file !== 'string') throw new Error(`Missing manifest entry ${key}`);
  files.add(item.file);
  for (const css of item.css ?? []) files.add(css);
  for (const dependency of item.imports ?? []) visit(dependency, files, seen);
  for (const dependency of item.dynamicImports ?? []) visit(dependency, deferred, deferredSeen);
};
const deferredSeen = new Set();
visit(entries[0], initial, new Set());
for (const file of initial) deferred.delete(file);
const measure = (files) => [...files].sort().map((file) => {
  const bytes = readFileSync(resolve(dist, file));
  return { file, bytes: bytes.length, gzip_bytes: gzipSync(bytes).length };
});
const initialFiles = measure(initial);
const deferredFiles = measure(deferred);
const totals = (files) => files.reduce((sum, file) => ({ bytes: sum.bytes + file.bytes, gzip_bytes: sum.gzip_bytes + file.gzip_bytes }), { bytes: 0, gzip_bytes: 0 });
console.log(JSON.stringify({ initial: { ...totals(initialFiles), files: initialFiles }, deferred: { ...totals(deferredFiles), files: deferredFiles }, scope: 'Production JS and CSS only. Excludes runtime, images, fonts and network timing.' }, null, 2));
