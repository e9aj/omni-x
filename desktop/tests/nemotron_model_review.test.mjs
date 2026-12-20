import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const source = readFileSync(new URL("../src/NemotronModelReview.tsx", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
  jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
const mod = { exports: {} };
new Function("module", "exports", "require", js)(mod, mod.exports, require);
const render = local => renderToStaticMarkup(React.createElement(mod.exports.default, { local }));
test("hosted review distinguishes model licence, trial limits and unverified pricing", () => {
  const html = render(false);
  assert.match(html, /OpenMDW 1.1/);
  assert.match(html, /internal testing and evaluation/);
  assert.match(html, /account pricing are unverified/);
  assert.match(html, /tool calling disabled/);
  assert.match(html, /build.nvidia.com/);
});
test("local review does not assert model identity or operating cost", () => {
  const html = render(true);
  assert.match(html, /does not verify the model/);
  assert.doesNotMatch(html, /Production use requires a separate subscription/);
});
