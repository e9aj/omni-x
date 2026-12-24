import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

test("late finding history cannot appear in another finding", async () => {
  function load(name, dependencies = {}) {
    const source = readFileSync(new URL(name, import.meta.url), "utf8");
    const code = ts.transpileModule(source, { compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
    } }).outputText;
    const module = { exports: {} };
    new Function("module", "exports", "require", code)(module, module.exports, id => {
      if (!(id in dependencies)) throw new Error(id);
      return dependencies[id];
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
  const invoke = () => new Promise(done => { resolve = done; });
  const jsx = (type, props) => ({ type, props });
  const stub = () => null;
  const Component = load("./GuardianFindingHistory.tsx", {
    react, "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") },
    "@tauri-apps/api/core": { invoke }, "./guardian-finding-history": load("./guardian-finding-history.ts"),
    "./GuardianRetestInspection": stub, "./GuardianRiskInspection": stub, "./GuardianPlanInspection": stub,
    "./GuardianRetestComparison": stub, "./GuardianFindingLineage": stub,
  }).default;
  let props = { assessment: { id: "assessment" }, findingId: "first", updated: 1, disabled: false, carried: false, onStage: stub };
  const render = () => { cursor = 0; return Component(props); };
  function find(tree) {
    if (Array.isArray(tree)) return tree.map(find).find(Boolean);
    if (!tree || typeof tree !== "object") return null;
    if (tree.type === "button" && tree.props.children === "Load finding history") return tree;
    return find(tree.props?.children);
  }
  find(render()).props.onClick();
  props = { ...props, findingId: "second" };
  render();
  resolve({ assessment_id: "assessment", finding_id: "first", updated: 1,
    finding_created: 1, events: [], next_before: null, provenance: "saved_decisions_not_independent_verification" });
  await new Promise(done => setImmediate(done));
  assert.equal(slots[0], null);
  assert.deepEqual(slots[1], []);
});
