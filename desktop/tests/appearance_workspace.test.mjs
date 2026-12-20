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
  const source = readFileSync(new URL(`../src/${name}.tsx`, import.meta.url), "utf8");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports);
  return module.exports;
}
const Workspace = load("AppearanceWorkspace").default;
const appearance = { theme: "dark", density: "comfortable", fontSize: 14, sidebarWidth: 296,
  contextWidth: 428, contextVisible: true, reducedMotion: false, accent: "white" };
const noop = () => {};
function props(overrides = {}) {
  return { connected: true, instructionsDisabled: false, stageCustomInstructions: noop,
    appearance, updateAppearance: noop, sidebarCollapsed: false, setSidebarCollapsed: noop,
    workspaceProfilesState: "unloaded", refreshWorkspaceProfiles: noop, workspaceProfileImportRevisionRef: { current: 0 },
    setWorkspaceProfileImportReview: noop, setWorkspaceProfileNotice: noop, workspaceProfileName: "",
    setWorkspaceProfileName: noop, workspaceProfiles: [], saveWorkspaceProfile: noop, workspaceProfileImportOpen: true,
    setWorkspaceProfileImportOpen: noop, loadWorkspaceProfileFile: noop, workspaceProfileImport: "",
    setWorkspaceProfileImport: noop, reviewWorkspaceProfile: noop, importWorkspaceProfile: noop,
    workspaceProfileNotice: "", workspacePreferenceUndo: null, restoreWorkspacePreferences: noop,
    setWorkspacePreferenceUndo: noop, workforce: [], workflows: [], workspaceActivationBusy: false,
    workspaceProfileExportBusy: false, applyWorkspaceProfile: noop, exportWorkspaceProfile: noop,
    deleteWorkspaceProfile: noop, profile: { communication: "balanced", defaultReasoning: "standard" }, ...overrides };
}
test("profile controls stay unavailable until local preferences are loaded", () => {
  const html = renderToStaticMarkup(React.createElement(Workspace, props()));
  assert.match(html, /Loading workspace profiles/);
  assert.doesNotMatch(html, /Save workspace profile|Confirm import of reviewed profile/);
});
test("a changed profile source cannot display an earlier import confirmation", () => {
  const review = { exactSource: "original", profile: { name: "Example", appearance, sidebarCollapsed: false,
    communication: "balanced", reasoning: "standard" } };
  const html = renderToStaticMarkup(React.createElement(Workspace, props({ workspaceProfilesState: "ready",
    workspaceProfileImport: "changed", workspaceProfileImportReview: review })));
  assert.match(html, /Review profile preferences/);
  assert.doesNotMatch(html, /Confirm import of reviewed profile/);
  const reviewed = renderToStaticMarkup(React.createElement(Workspace, props({ workspaceProfilesState: "ready",
    workspaceProfileImport: "original", workspaceProfileImportReview: review })));
  assert.match(reviewed, /Confirm import of reviewed profile/);
});
