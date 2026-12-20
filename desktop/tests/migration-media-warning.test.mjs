import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const source = readFileSync(new URL("../src/MigrationMediaWarning.tsx", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
  target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
const module = { exports: {} };
const require = (await import("node:module")).createRequire(import.meta.url);
new Function("module", "exports", "require", js)(module, module.exports, require);
const View = module.exports.default;
const render = count => renderToStaticMarkup(React.createElement(View, { count }));

test("warns about recognised omitted media without displaying source payloads", () => {
  assert.match(render(1), /1 recognised media block is/);
  assert.match(render(2), /2 recognised media blocks are/);
  assert.match(render(2), /Only text is imported/);
  assert.match(render(2), /Review the original export separately/);
});

test("invalid or absent counts produce no misleading warning", () => {
  for (const value of [undefined, null, 0, -1, 1.5, "2", 25_000_001]) assert.equal(render(value), "");
});
