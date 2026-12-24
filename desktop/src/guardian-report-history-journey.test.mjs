import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

test("late report receipts cannot cross assessment revisions", async () => {
  function load(name, deps = {}) {
    const code = ts.transpileModule(readFileSync(new URL(name, import.meta.url), "utf8"), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
    }).outputText;
    const module = { exports: {} };
    new Function("module", "exports", "require", code)(module, module.exports, id => {
      if (!(id in deps)) throw new Error(id);
      return deps[id];
    });
    return module.exports;
  }
  const slots = [];
  let cursor = 0;
  const react = {
    useState(initial) {
      const index = cursor++;
      if (!(index in slots)) slots[index] = initial;
      return [slots[index], value => { slots[index] = typeof value === "function" ? value(slots[index]) : value; }];
    },
    useRef(initial) { const index = cursor++; return slots[index] ??= { current: initial }; },
    useEffect() {},
  };
  let resolve;
  const jsx = (type, props) => ({ type, props });
  const Component = load("./GuardianReportHistory.tsx", {
    react, "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") },
    "@tauri-apps/api/core": { invoke: () => new Promise(done => { resolve = done; }) },
    "./guardian-report-history": load("./guardian-report-history.ts"),
  }).default;
  let props = { assessment: { id: "first", updated: 1, targets: ["workspace://current"] }, disabled: false };
  function render() { cursor = 0; return Component(props); }
  function find(tree, type) {
    if (Array.isArray(tree)) return tree.map(item => find(item, type)).find(Boolean);
    if (!tree || typeof tree !== "object") return null;
    return tree.type === type ? tree : find(tree.props?.children, type);
  }
  find(render(), "select").props.onChange({ target: { value: "workspace://current" } });
  find(render(), "button").props.onClick();
  props = { ...props, assessment: { ...props.assessment, updated: 2 } };
  render();
  resolve({ assessment_id: "first", updated: 1, target: "workspace://current", receipts: [],
    next_before_id: null, comparison: null, provenance: "saved_unverified_receipts_no_finding_comparison" });
  await new Promise(done => setImmediate(done));
  assert.equal(slots[1], null);
});
