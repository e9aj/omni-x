import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = readFileSync(new URL("../src/GoalDispatchWindow.tsx", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
  target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
const module = { exports: {} };
new Function("module", "exports", "require", js)(module, module.exports, (path) =>
  path === "@tauri-apps/api/core" ? { invoke: () => { throw Error("Unexpected request"); } } : require(path));
const Window = module.exports.default;

test("draft exposes optional review and existing goal discloses the deadline", () => {
  const goal = { id: "test", state: "draft", updated: 1, steps: [{ id: "step" }] };
  const draft = renderToStaticMarkup(React.createElement(Window, { goal, disabled: false, onSaved: () => {} }));
  assert.match(draft, /Limit the dispatch window/);
  assert.match(draft, /Preview dispatch window/);
  const active = renderToStaticMarkup(React.createElement(Window, { goal: { ...goal, state: "active",
    steps: [{ id: "step", dispatch_window: { seconds: 60, started_at: 1700000000 } }] },
    disabled: false, onSaved: () => {} }));
  assert.match(active, /Dispatch deadline/);
  assert.match(active, /Already-running work is not interrupted/);
  assert.doesNotMatch(active, /Save reviewed dispatch window/);
});
