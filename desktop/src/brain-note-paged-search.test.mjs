import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function mount(invoke, onOpen) {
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
      if (!(index in slots)) slots[index] = { current: initial };
      return slots[index];
    },
  };
  const jsx = (type, props) => ({ type, props });
  const source = readFileSync(new URL("./BrainNotePagedSearch.tsx", import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, name => {
    if (name === "react") return react;
    if (name === "react/jsx-runtime") return { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") };
    if (name === "@tauri-apps/api/core") return { invoke };
    throw new Error(`Unexpected dependency ${name}`);
  });
  return () => { cursor = 0; return module.exports.default({ connected: true, onOpen }); };
}
function find(tree, predicate) {
  if (Array.isArray(tree)) return tree.map(item => find(item, predicate)).find(Boolean);
  if (!tree || typeof tree !== "object") return undefined;
  return predicate(tree) ? tree : find(tree.props?.children, predicate);
}
const element = (tree, type, label) => {
  const found = find(tree, item => item.type === type && (label === undefined || item.props.children === label));
  assert.ok(found, `Missing ${type} ${label ?? ""}`);
  return found.props;
};
const settle = () => new Promise(resolve => setImmediate(resolve));
const snapshot = "a".repeat(64);
const page = (offset, next_offset, path = "fixture.md") => ({
  offset, next_offset, scanned: 1, listed: 2, skipped: 0, listing_limited: false, extended: false,
  snapshot, writes_performed: false, results: [{ path, snippet: "Example", score: 1 }],
});

test("pages use the original snapshot, permit back navigation and open only validated paths", async () => {
  const calls = [], opened = [];
  const render = mount(async (command, args) => {
    calls.push([command, args]);
    return args.offset === 0 ? page(0, 1) : page(1, null, "second.md");
  }, path => opened.push(path));
  element(render(), "input").onChange({ target: { value: "example" } });
  element(render(), "form").onSubmit({ preventDefault() {} }); await settle();
  element(render(), "button", "Search next range").onClick(); await settle();
  assert.deepEqual(calls[1], ["backend_brain_note_search_page", { query: "example", offset: 1, snapshot, extended: false }]);
  element(render(), "button", "second.md").onClick();
  assert.deepEqual(opened, ["second.md"]);
  element(render(), "button", "Previous range").onClick(); await settle();
  assert.deepEqual(calls[2][1], { query: "example", offset: 0, snapshot, extended: false });
});

test("extended search is opt-in and rejects a response for a different scope", async () => {
  const calls = [];
  const render = mount(async (_command, args) => {
    calls.push(args);
    return page(0, 1);
  }, () => {});
  element(render(), "input").onChange({ target: { value: "example" } });
  const checkbox = find(render(), item => item.type === "input" && item.props.type === "checkbox").props;
  checkbox.onChange({ target: { checked: true } });
  element(render(), "form").onSubmit({ preventDefault() {} }); await settle();
  assert.equal(calls[0].extended, true);
  assert.equal(find(render(), item => item.type === "button" && item.props.children === "fixture.md"), undefined);
  assert.ok(find(render(), item => item.props?.role === "status"));
});

test("extended results beyond the default limit remain browsable", async () => {
  const calls = [], opened = [];
  const render = mount(async (_command, args) => {
    calls.push(args);
    return { ...page(args.offset, args.offset < 1000 ? args.offset + 100 : null,
      args.offset === 1000 ? "late.md" : "fixture.md"),
      scanned: args.offset < 1000 ? 100 : 2, listed: 1002, extended: true };
  }, path => opened.push(path));
  element(render(), "input").onChange({ target: { value: "example" } });
  find(render(), item => item.type === "input" && item.props.type === "checkbox").props.onChange({ target: { checked: true } });
  element(render(), "form").onSubmit({ preventDefault() {} }); await settle();
  assert.equal(calls[0].extended, true);
  for (let i = 0; i < 10; i++) {
    element(render(), "button", "Search next range").onClick(); await settle();
  }
  element(render(), "button", "late.md").onClick();
  assert.deepEqual(opened, ["late.md"]);
  assert.equal(calls.at(-1).offset, 1000);
});

test("changed snapshots and unsafe result paths clear results and require a fresh search", async () => {
  let count = 0;
  const render = mount(async () => ++count === 1 ? page(0, 1) : { ...page(1, null), snapshot: "b".repeat(64) }, () => {});
  element(render(), "input").onChange({ target: { value: "example" } });
  element(render(), "form").onSubmit({ preventDefault() {} }); await settle();
  element(render(), "button", "Search next range").onClick(); await settle();
  assert.equal(find(render(), item => item.type === "button" && item.props.children === "fixture.md"), undefined);
  assert.ok(find(render(), item => item.props?.role === "status"));
  const unsafe = mount(async () => page(0, 1, "../outside.md"), () => assert.fail("unsafe open"));
  element(unsafe(), "input").onChange({ target: { value: "example" } });
  element(unsafe(), "form").onSubmit({ preventDefault() {} }); await settle();
  assert.equal(find(unsafe(), item => item.type === "button" && item.props.children === "../outside.md"), undefined);
});
