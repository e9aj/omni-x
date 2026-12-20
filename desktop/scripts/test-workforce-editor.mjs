import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { createElement, isValidElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({ root: fileURLToPath(new URL("../", import.meta.url)),
  server: { middlewareMode: true, hmr: false }, appType: "custom" });
try {
  const { default: Editor } = await server.ssrLoadModule("/src/WorkforceEditor.tsx");
  const calls = [];
  let tasks = [{ role: "Reviewer", prompt: "Review locally" }];
  const props = {
    status: { connected: true }, swarmContext: "", swarmExternalAllowed: false,
    swarmTasks: tasks, swarmLimit: 6, swarmTokenLimit: 1000, swarmSubmitting: false,
    workforceName: "Example", workforceSaving: false, workforceRestoring: false,
    workforce: [], setSwarmTasks: (update) => { tasks = update(tasks); },
    setSwarmContext: () => {}, setSwarmExternalAllowed: () => {}, setSwarmLimit: () => {},
    setSwarmTokenLimit: () => {}, setWorkforceName: () => {}, setWorkforceEditing: () => {},
    setWorkforceVersionSelected: () => {}, setModelsError: () => {},
    startSwarm: () => calls.push("start"), previewWorkforce: async () => calls.push("preview"),
    saveWorkforce: async (update) => calls.push(["save", update]),
    refreshWorkforce: async () => {}, deleteWorkforce: async () => {},
    refreshWorkforceHistory: async () => {}, restoreWorkforceVersion: async () => {},
  };
  const html = renderToStaticMarkup(createElement(Editor, props));
  assert.match(html, /Run specialists/);
  assert.match(html, /Allow approved external specialists for this run/);
  assert.match(html, /Estimated token allowance/);
  assert.match(html, /not a billing cap/);
  assert.match(renderToStaticMarkup(createElement(Editor, { ...props, status: { connected: false } })),
    /<button[^>]*disabled=""[^>]*>Start specialists/);
  function all(node) {
    if (Array.isArray(node)) return node.flatMap(all);
    if (!isValidElement(node)) return [];
    return [node, ...all(node.props.children)];
  }
  // Render under React's hook dispatcher while retaining the element tree for
  // the existing callback assertions. Direct component invocation is invalid.
  let tree;
  function CaptureEditor() { tree = Editor(props); return tree; }
  renderToStaticMarkup(createElement(CaptureEditor));
  const nodes = all(tree);
  const role = nodes.find((node) => node.type === "input" && node.props.value === "Reviewer");
  assert.ok(role);
  role.props.onChange({ target: { value: "Verifier" } });
  assert.equal(tasks[0].role, "Verifier");
  nodes.find((node) => node.type === "form").props.onSubmit();
  nodes.find((node) => node.type === "button" && node.props.children === "Simulate team plan").props.onClick();
  nodes.find((node) => node.type === "button" && node.props.children === "Save team").props.onClick();
  assert.deepEqual(calls, ["start", "preview", ["save", false]]);
  console.log("Workforce editor rendering, permission state and action checks passed");
} finally {
  await server.close();
}
