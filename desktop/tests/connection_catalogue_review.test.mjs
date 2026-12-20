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
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports); return module.exports;
}
const { catalogueSnapshot, compareCatalogues } = load("connection-catalogue-review");

test("compares exact advertised IDs without changing either snapshot", () => {
  const before = catalogueSnapshot({ models: ["b", "A", "a"] }, 1);
  const after = catalogueSnapshot({ models: ["c", "a"] }, 2);
  assert.deepEqual(compareCatalogues(before, after), { added: ["c"], removed: ["A", "b"], unchanged: ["a"] });
  assert.deepEqual(before.models, ["A", "a", "b"]);
  assert.deepEqual(catalogueSnapshot({ models: [] }, 3).models, []);
});

test("invalid, duplicate, oversized or control-bearing responses fail closed", () => {
  for (const models of [null, ["a", "a"], [" a"], ["bad\nname"], ["\u202efoo"], ["x".repeat(201)], Array(201).fill("a")]) {
    assert.throws(() => catalogueSnapshot({ models }, 1));
  }
  assert.throws(() => catalogueSnapshot({ models: ["a"] }, NaN));
});

test("opening the review does not discover or select a model", () => {
  const View = load("ConnectionCatalogueReview").default;
  const html = renderToStaticMarkup(React.createElement(View, { id: "fixture", name: "Local fixture", model: "model", disabled: false }));
  assert.match(html, /Request model discovery/);
  assert.match(html, /separate approval/);
  assert.doesNotMatch(html, /Use latest as baseline/);
});
