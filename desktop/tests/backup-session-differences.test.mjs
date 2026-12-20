import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  let source;
  for (const ext of [".tsx", ".ts"]) {
    try { source = readFileSync(new URL(`../src/${name}${ext}`, import.meta.url), "utf8"); break; } catch {}
  }
  if (!source) throw Error("Missing local module");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports, path => {
    if (path === "@tauri-apps/api/core") return { invoke: () => { throw Error("Unexpected request"); } };
    return path.startsWith("./") ? load(path.slice(2)) : require(path);
  });
  cache.set(name, module.exports); return module.exports;
}
const { parseSessionDifferences } = load("backup-session-differences");
const View = load("BackupSessionDifferences").BackupSessionDifferences;
const snapshot = { archive_sha256: "a".repeat(64), current_sha256: "b".repeat(64),
  counts: { current_only: 0, recovered_only: 0, different: 1, same: 1 },
  changes: [{ state: "different", current_title: "Current", recovered_title: "Archived" }],
  offset: 0, next_offset: null, writes_performed: false };

test("validates title-only comparison and rejects changed or malformed evidence", () => {
  assert.deepEqual(parseSessionDifferences(snapshot, 0), snapshot);
  for (const patch of [{ writes_performed: true }, { current_sha256: "invalid" }, { next_offset: 50 },
    { changes: [{ state: "different", current_title: "bad\ntext", recovered_title: "old" }] },
    { changes: [{ state: "current_only", current_title: "current", recovered_title: "old" }] }]) {
    assert.throws(() => parseSessionDifferences({ ...snapshot, ...patch }, 0));
  }
  assert.throws(() => parseSessionDifferences(snapshot, 0, { ...snapshot, current_sha256: "c".repeat(64) }));
});

test("opening the review does not authenticate, reveal titles or modify data", () => {
  const html = renderToStaticMarkup(React.createElement(View, { connected: true }));
  assert.match(html, /Titles may contain private information/);
  assert.match(html, /Compare session titles/);
  assert.doesNotMatch(html, /Current|Archived/);
});
