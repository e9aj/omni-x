import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { gzipSync } from "node:zlib";
import { build } from "vite";

const app = readFileSync(resolve("src/App.tsx"), "utf8");
const view = readFileSync(resolve("src/CouncilView.tsx"), "utf8");
const newline = app.includes("\r\n") ? "\r\n" : "\n";
const start = '        ) : section === "Council" ? (' + newline;
const end = '        ) : section === "Models" ? (';
const viewStart = '  return (' + newline;
const viewEnd = '  );' + newline + '}';
const vi = view.indexOf(viewStart);
const vj = view.lastIndexOf(viewEnd);
const ai = app.indexOf(start);
const aj = app.indexOf(end, ai);
const lazy = 'const CouncilView = lazy(() => import("./CouncilView").then((module) => ({ default: module.CouncilView })));';
if (vi < 0 || vj < vi || ai < 0 || aj < ai || !app.includes(lazy)) {
  throw new Error("Council comparison markers changed");
}
const inline = (app.slice(0, ai + start.length)
  + view.slice(vi + viewStart.length, vj)
  + app.slice(aj)).replace(lazy + newline, "");

async function measure(source) {
  const result = await build({
    logLevel: "silent",
    build: { write: false },
    plugins: [{
      name: "compare-council-startup",
      enforce: "pre",
      transform(_code, id) {
        if (id.split("?")[0].replaceAll("\\", "/").endsWith("/src/App.tsx")) return source;
      },
    }],
  });
  const manifest = JSON.parse(result.output.find((item) => item.fileName === ".vite/manifest.json").source);
  const entries = Object.keys(manifest).filter((key) => manifest[key].isEntry);
  if (entries.length !== 1) throw new Error("Expected one entry");
  const files = new Set();
  const visit = (key) => {
    const item = manifest[key];
    if (!item) throw new Error("Missing manifest entry");
    if (files.has(item.file)) return;
    files.add(item.file);
    for (const css of item.css ?? []) files.add(css);
    for (const dependency of item.imports ?? []) visit(dependency);
  };
  visit(entries[0]);
  let bytes = 0;
  let gzipBytes = 0;
  for (const name of files) {
    const asset = result.output.find((item) => item.fileName === name);
    if (!asset) throw new Error("Missing production asset");
    const content = Buffer.from(asset.type === "chunk" ? asset.code : asset.source);
    bytes += content.length;
    gzipBytes += gzipSync(content).length;
  }
  return { bytes, gzip_bytes: gzipBytes, files: files.size };
}

const inlineResult = await measure(inline);
const deferredResult = await measure(app);
if (readFileSync(resolve("src/App.tsx"), "utf8") !== app || readFileSync(resolve("src/CouncilView.tsx"), "utf8") !== view) {
  throw new Error("Source changed during comparison");
}
console.log(JSON.stringify({
  inline: inlineResult,
  deferred: deferredResult,
  initial_bytes_removed: inlineResult.bytes - deferredResult.bytes,
  initial_gzip_bytes_removed: inlineResult.gzip_bytes - deferredResult.gzip_bytes,
  scope: "Same-checkout production static JS/CSS graph. Does not measure WebView or input latency.",
}, null, 2));
