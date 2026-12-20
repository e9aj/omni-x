import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const require = createRequire(import.meta.url);
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  let source;
  for (const ext of [".tsx", ".ts"]) {
    try { source = readFileSync(new URL(`../src/${name}${ext}`, import.meta.url), "utf8"); break; } catch {}
  }
  if (!source) throw Error(`Missing module ${name}`);
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports);
  return module.exports;
}
const Workspace = load("MarkdownKnowledgeWorkspace").default;
const unexpected = () => { throw Error("Unexpected action during rendering"); };

test("the deferred workspace exposes source inspection and locks journal removal until tools load", () => {
  const html = renderToStaticMarkup(React.createElement(Workspace, {
    connected: true, toolsReady: false, studioSaving: false, markdownMigrationPath: "",
    markdownMigrationDestination: "", markdownSelectionMode: false, markdownMigrationStatus: "",
    markdownMigrationBusy: false, markdownRecoveryIssue: "Recovery loading", markdownMigrationUnconfirmed: [],
    setMarkdownMigrationPath: unexpected, setMarkdownMigrationDestination: unexpected,
    setMarkdownMigrationPreview: unexpected, setMarkdownSelectionMode: unexpected, setMarkdownSelectedPages: unexpected,
    setMarkdownMigrationConfirming: unexpected, setMarkdownMigrationStatus: unexpected,
    inspectMarkdownMigration: unexpected, inspectMarkdownMigrationPage: unexpected, importMarkdownMigration: unexpected,
    discardUnreadableMarkdownRecovery: unexpected, inspectUnconfirmedMarkdownNote: unexpected,
    releaseReviewedDifferentMarkdownNote: unexpected, stageReviewedLocalDraft: unexpected,
  }));
  assert.match(html, /Markdown source path/);
  assert.match(html, /disabled=""[^>]*>Inspect Markdown source/);
  assert.match(html, /disabled=""[^>]*>Discard recovery metadata/);
  assert.doesNotMatch(html, /Confirm complete-file import/);
});
