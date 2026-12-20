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
  if (!source) throw Error(`Missing local module: ${name}`);
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports, path =>
    path === "@tauri-apps/api/core" ? { invoke: () => { throw Error("Unexpected request"); } }
      : path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports);
  return module.exports;
}
const module = load("WorkforceTrial");

test("initial review makes no request and explains explicit bounded consent", () => {
  const html = renderToStaticMarkup(React.createElement(module.WorkforceTrial, { proposalId: "fixture" }));
  assert.match(html, /Non-sensitive test case/);
  assert.match(html, /Preview evaluation/);
  assert.match(html, /Tools and delegation are disabled/);
  assert.match(html, /do not approve or apply changes/);
  assert.doesNotMatch(html, /Run controlled evaluation/);
});
