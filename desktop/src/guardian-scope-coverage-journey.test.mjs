import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

test("scope pages remain bounded and late responses cannot replace a changed assessment", async () => {
  function load(name, dependencies = {}) {
    const source = readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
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
    useRef(initial) {
      const index = cursor++;
      return slots[index] ??= { current: initial };
    },
    useEffect() {},
  };
  const pending = [];
  const invoke = (command, args) => new Promise(resolve => pending.push({ command, args, resolve }));
  const jsx = (type, props) => ({ type, props });
  const coverage = load("guardian-scope-coverage.ts");
  const Component = load("GuardianScopeCoverage.tsx", {
    react, "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") },
    "@tauri-apps/api/core": { invoke }, "./guardian-scope-coverage": coverage,
    "./GuardianScopeGapPlanning": () => null,
  }).GuardianScopeCoverageReview;
  const targets = Array.from({ length: 6 }, (_, i) => `workspace://fixture-${i}`);
  const methods = Array.from({ length: 5 }, (_, i) => `review_${i}`);
  const assessment = { id: "fixture", updated: 1, targets, methods };
  const response = { assessment_id: "fixture", updated: 1,
    provenance: "saved_activity_not_complete_or_independently_verified",
    rows: targets.flatMap(target => methods.map(method => ({ target, method, recorded: 0, partial: 0, unverified_imports: 0 }))) };
  let props = { assessment, disabled: false, onStage: () => false };
  const render = () => { cursor = 0; return Component(props); };
  function all(tree, predicate, found = []) {
    if (Array.isArray(tree)) { for (const item of tree) all(item, predicate, found); }
    else if (tree && typeof tree === "object") {
      if (predicate(tree)) found.push(tree);
      all(tree.props?.children, predicate, found);
    }
    return found;
  }
  const button = (tree, label) => all(tree, node => node.type === "button" && node.props.children === label)[0];
  const settle = () => new Promise(resolve => setImmediate(resolve));
  button(render(), "Review saved scope coverage").props.onClick();
  assert.equal(pending[0].command, "backend_security_workspace");
  pending[0].resolve(response); await settle();
  let tree = render();
  assert.equal(all(tree, node => node.type === "li").length, 25);
  button(tree, "Next page").props.onClick();
  tree = render();
  assert.equal(all(tree, node => node.type === "li").length, 5);
  button(tree, "Previous page").props.onClick();
  assert.equal(all(render(), node => node.type === "li").length, 25);
  button(render(), "Review saved scope coverage").props.onClick();
  props = { ...props, assessment: { ...assessment, updated: 2 } };
  render();
  pending[1].resolve(response); await settle();
  assert.equal(all(render(), node => node.type === "li").length, 0);
});
