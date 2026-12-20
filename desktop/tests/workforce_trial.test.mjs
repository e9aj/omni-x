import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = readFileSync(new URL("../src/WorkforceTrial.tsx", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
  target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
const module = { exports: {} };
new Function("module", "exports", "require", js)(module, module.exports, path =>
  path === "@tauri-apps/api/core" ? { invoke: () => { throw Error("Unexpected request"); } } : require(path));

test("initial review makes no request and explains explicit bounded consent", () => {
  const html = renderToStaticMarkup(React.createElement(module.exports.WorkforceTrial, { proposalId: "fixture" }));
  assert.match(html, /Non-sensitive test case/);
  assert.match(html, /Preview evaluation/);
  assert.match(html, /Tools and delegation are disabled/);
  assert.match(html, /do not approve or apply changes/);
  assert.doesNotMatch(html, /Run controlled evaluation/);
});
