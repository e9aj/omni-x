import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

// Exercise the actual disclosure's state and toggle handler without loading a
// browser or the optional recovery module.
function disclosureHarness() {
  const source = readFileSync(new URL("./OfflineRecoveryDisclosure.tsx", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  let requested = false;
  const lazyLoads = [];
  const jsx = (type, props) => ({ type, props });
  const react = {
    useState: () => [requested, value => { requested = value; }],
    lazy: loader => { lazyLoads.push(loader); return "lazy-review"; },
    Suspense: "suspense",
  };
  const module = { exports: {} };
  new Function("module", "exports", "require", compiled)(module, module.exports, key => {
    if (key === "react") return react;
    if (key === "react/jsx-runtime") return { jsx, jsxs: jsx };
    if (key === "./FeatureLoadBoundary") return { FeatureLoadBoundary: "boundary" };
    throw new Error("Unexpected dependency");
  });
  return { render: props => module.exports.default(props), lazyLoads };
}

test("recovery stays unmounted until opened and retains its state on closing", () => {
  const { render, lazyLoads } = disclosureHarness();
  const props = { connected: false, draft: "unsent", onCheck: async () => false };
  const closed = render(props);
  assert.equal(closed.type, "details");
  assert.equal(closed.props.children[0].type, "summary");
  assert.equal(closed.props.children[1], false);
  assert.equal(lazyLoads.length, 1); // React invokes the loader only when rendered.
  closed.props.onToggle({ currentTarget: { open: false } });
  assert.equal(render(props).props.children[1], false);
  closed.props.onToggle({ currentTarget: { open: true } });
  const opened = render(props).props.children[1];
  assert.equal(opened.type, "boundary");
  assert.deepEqual(opened.props.children.props.children.props, props);
  closed.props.onToggle({ currentTarget: { open: false } });
  assert.equal(render(props).props.children[1].type, "boundary");
});
