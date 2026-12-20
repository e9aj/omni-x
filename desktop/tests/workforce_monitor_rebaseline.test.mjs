import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = readFileSync(new URL("../src/WorkforceMonitorRebaseline.tsx", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
  target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
const module = { exports: {} };
new Function("module", "exports", "require", js)(module, module.exports, path =>
  path === "@tauri-apps/api/core" ? { invoke: () => { throw Error("Unexpected request"); } } : require(path));

test("monitoring correction requires explicit inspection before confirmation", () => {
  const html = renderToStaticMarkup(React.createElement(module.exports.WorkforceMonitorRebaseline, {
    proposalId: "test", sourceRevision: "source", appliedRevision: "applied", onSaved: () => {},
  }));
  assert.match(html, /Inspect corrected baseline/);
  assert.match(html, /original approval and instruction remain unchanged/);
  assert.doesNotMatch(html, /Record monitoring baseline/);
});
