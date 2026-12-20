import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function mount(invoke) {
  const slots = [];
  let cursor = 0;
  const react = {
    useState(initial) {
      const i = cursor++;
      if (!(i in slots)) slots[i] = initial;
      return [slots[i], value => { slots[i] = value; }];
    },
    useRef(initial) {
      const i = cursor++;
      if (!(i in slots)) slots[i] = { current: initial };
      return slots[i];
    },
  };
  const jsx = (type, props) => ({ type, props });
  const source = readFileSync(new URL("./BackupStageDiagnosis.tsx", import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText;
  const module = { exports: {} };
  const navigation = { exports: {} };
  const navigationSource = readFileSync(new URL("./backup-diagnosis-navigation.ts", import.meta.url), "utf8");
  const navigationCode = ts.transpileModule(navigationSource, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  new Function("module", "exports", navigationCode)(navigation, navigation.exports);
  new Function("module", "exports", "require", code)(module, module.exports, id => {
    if (id === "react") return react;
    if (id === "react/jsx-runtime") return { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") };
    if (id === "@tauri-apps/api/core") return { invoke };
    if (id === "./backup-diagnosis-navigation") return navigation.exports;
    throw new Error(id);
  });
  return () => { cursor = 0; return module.exports.BackupStageDiagnosis({ connected: true }); };
}
function find(tree, predicate) {
  if (Array.isArray(tree)) return tree.map(child => find(child, predicate)).find(Boolean);
  if (!tree || typeof tree !== "object") return undefined;
  return predicate(tree) ? tree : find(tree.props?.children, predicate);
}
const settle = () => new Promise(resolve => setImmediate(resolve));
const response = {
  database_state: "match", notes: { match: 0, missing: 51, different: 0, unavailable: 0 },
  snapshot: "a".repeat(64), differences: [{ path: "a.md", state: "missing" }],
  offset: 0, next_offset: 50, writes_performed: false, full_stage_verified: false,
};
function form() {
  const input = { value: "synthetic passphrase", reportValidity: () => true };
  return { input, elements: { namedItem: () => input } };
}
test("inspection clears passphrases and binds subsequent pages to the same snapshot", async () => {
  const calls = [];
  const render = mount(async (command, body) => {
    calls.push([command, body]);
    return body.offset ? { ...response, offset: 50, next_offset: null } : response;
  });
  const f = form();
  find(render(), node => node.type === "form").props.onSubmit({ preventDefault() {}, currentTarget: f });
  await settle();
  assert.equal(f.input.value, "");
  const next = find(render(), node => node.type === "button" && node.props.children === "Inspect next page");
  f.input.value = "synthetic passphrase";
  next.props.onClick({ currentTarget: { form: f } }); await settle();
  assert.equal(calls[0][0], "backend_backup_stage_diagnose");
  assert.equal(calls[1][1].snapshot, response.snapshot);
  assert.equal(calls[1][1].offset, 50);
  assert.equal(f.input.value, "");
});
test("changed or unsafe responses cannot be presented as a successful diagnosis", async () => {
  let resolve;
  const render = mount(() => new Promise(done => { resolve = done; }));
  const f = form();
  find(render(), node => node.type === "form").props.onSubmit({ preventDefault() {}, currentTarget: f });
  const archive = find(render(), node => node.type === "input" && node.props.value === "");
  archive.props.onChange({ target: { value: "different" } });
  resolve(response); await settle();
  assert.equal(find(render(), node => node.type === "button" && node.props.children === "Inspect next page"), undefined);
});
test("a response claiming writes or complete verification is rejected", async () => {
  const render = mount(async () => ({ ...response, full_stage_verified: true }));
  find(render(), node => node.type === "form").props.onSubmit({ preventDefault() {}, currentTarget: form() });
  await settle();
  assert.equal(find(render(), node => node.type === "button" && node.props.children === "Inspect next page"), undefined);
});
