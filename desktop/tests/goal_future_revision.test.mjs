import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = readFileSync(new URL("../src/GoalFutureRevision.tsx", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
  target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
const module = { exports: {} };
new Function("module", "exports", "require", js)(module, module.exports, (path) =>
  path === "@tauri-apps/api/core" ? { invoke: () => { throw Error("Unexpected request"); } } : require(path));
const Revision = module.exports.GoalFutureRevision;

test("only untouched future milestones can be selected, with review required", () => {
  const props = { goalId: "goal", cursor: 0, connected: true, onSaved: () => {}, steps: [
    { id: "current", title: "Current task", state: "pending", attempts: 0 },
    { id: "next", title: "Untouched work", state: "pending", attempts: 0 },
    { id: "used", title: "Previously attempted", state: "pending", attempts: 1 },
    { id: "done", title: "Completed work", state: "accepted", attempts: 0 },
  ] };
  const html = renderToStaticMarkup(React.createElement(Revision, props));
  assert.match(html, /Untouched work/);
  assert.doesNotMatch(html, /Current task|Previously attempted|Completed work/);
  assert.match(html, /disabled=""[^>]*>Preview revision/);
  assert.doesNotMatch(html, /Save revision without resuming/);
  assert.equal(renderToStaticMarkup(React.createElement(Revision, { ...props, steps: props.steps.slice(0, 1) })), "");
});
