import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = readFileSync(new URL("../src/BrainLearningPanel.tsx", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
} }).outputText;
const module = { exports: {} };
const boundary = ({ children }) => children;
new Function("module", "exports", "require", script)(module, module.exports, (name) =>
  name === "./FeatureLoadBoundary" ? { FeatureLoadBoundary: boundary } : require(name));
const Panel = module.exports.default;
const props = {
  learning: { eligible_tasks: [], reviews: [] }, status: { connected: false }, learningBusy: false,
  learningTaskId: "", learningRating: 4, learningFeedback: "", learningProposal: "",
  learningProposalTargets: {}, workforce: [],
};
const empty = renderToStaticMarkup(React.createElement(Panel, props));
assert.match(empty, /Learn from task outcomes/);
assert.match(empty, /No unevaluated completed or failed tasks/);
assert.match(empty, /No task evaluations yet/);
const task = { id: "synthetic", agent_role: "Reviewer", preview: "Review fixture", duration_seconds: null, state: "completed" };
const populated = renderToStaticMarkup(React.createElement(Panel, { ...props, learning: { eligible_tasks: [task], reviews: [] } }));
assert.match(populated, /Review fixture/);
assert.match(populated, /Duration not recorded/);
assert.match(populated, /disabled=""[^>]*>Evaluate/);
