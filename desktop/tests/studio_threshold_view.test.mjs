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
  name = name.replace(/\.ts$/, "");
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

test("threshold review starts without applying or saving", () => {
  const { StudioMatrixThreshold } = load("StudioMatrixThreshold");
  const matrix = { title: "Fixture", options: ["A", "B"], criteria: [
    { label: "Speed", weight: 2, scores: [3, 4], note: "" },
  ] };
  const html = renderToStaticMarkup(React.createElement(StudioMatrixThreshold, {
    matrix, disabled: false, onApply: () => { throw Error("Unexpected change"); },
  }));
  assert.match(html, /Analyse score thresholds/);
  assert.match(html, /not a recommendation/);
  assert.doesNotMatch(html, /Apply reviewed threshold score/);
});
