import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

// Render the actual component handlers with controlled hooks and native saves.
function harness(file, dependencies) {
  const source = readFileSync(new URL(file, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
  } }).outputText;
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
  const jsx = (type, props) => ({ type, props });
  const module = { exports: {} };
  new Function("module", "exports", "require", compiled)(module, module.exports, name => {
    if (name === "react") return react;
    if (name === "react/jsx-runtime") return { jsx, jsxs: jsx };
    if (name in dependencies) return dependencies[name];
    throw new Error(`Unexpected dependency ${name}`);
  });
  return props => { cursor = 0; return module.exports.default(props); };
}

function find(node, predicate) {
  if (!node || typeof node !== "object") return undefined;
  if (predicate(node)) return node;
  for (const child of [node.props?.children].flat(Infinity)) {
    const found = find(child, predicate);
    if (found) return found;
  }
}
const button = (tree, label) => find(tree, item => item.type === "button" && item.props.children === label);
const checkbox = tree => find(tree, item => item.type === "input" && item.props.type === "checkbox");
const settle = () => new Promise(resolve => setImmediate(resolve));

test("current Screen export requires consent and freshness, handles cancellation and prevents duplicate saves", async () => {
  const calls = [];
  let finish;
  const render = harness("./ScreenTextCheckpoint.tsx", {
    "./screen-text-checkpoint": { createScreenTextCheckpoint: async text => ({ format: "checkpoint", text }), SCREEN_CHECKPOINT_MAX_BYTES: 100000 },
    "./ScreenRecoveredTextReview": {},
    "./save-reviewed-json": { saveReviewedJson: (...args) => { calls.push(args); return new Promise(resolve => { finish = resolve; }); } },
  });
  const props = { text: "reviewed", disabled: false };
  button(render(props), "Prepare current text for export").props.onClick();
  await settle();
  let tree = render(props);
  assert.equal(button(tree, "Save reviewed text checkpoint").props.disabled, true);
  checkbox(tree).props.onChange({ target: { checked: true } });
  tree = render(props);
  const save = button(tree, "Save reviewed text checkpoint").props.onClick;
  render({ ...props, text: "changed" });
  save();
  assert.equal(calls.length, 0);
  render(props);
  save(); save();
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0], ["screen-checkpoint", JSON.stringify({ format: "checkpoint", text: "reviewed" }, null, 2)]);
  finish(false);
  await settle();
  tree = render(props);
  assert.equal(button(tree, "Save reviewed text checkpoint").props.disabled, true);
  assert.ok(find(tree, item => item.props?.children === "Checkpoint save cancelled. Nothing was written."));
});

test("recovered export rechecks the latest draft after asynchronous confirmation", async () => {
  let confirm;
  const calls = [];
  const draft = { text: "reviewed", revision: 1 };
  const review = { text: "reviewed", revision: 1, json: "{}" };
  const render = harness("./ScreenRecoveredCheckpointExport.tsx", {
    "./screen-recovered-checkpoint-export": {
      prepareRecoveredCheckpointExport: async () => review,
      recoveredCheckpointExportMatches: (a, b) => a.text === b.text && a.revision === b.revision,
      confirmRecoveredCheckpointExport: () => new Promise(resolve => { confirm = resolve; }),
    },
    "./save-reviewed-json": { saveReviewedJson: async (...args) => { calls.push(args); return true; } },
  });
  const props = { draft, disabled: false };
  button(render(props), "Preview new checkpoint").props.onClick();
  await settle();
  checkbox(render(props)).props.onChange({ target: { checked: true } });
  button(render(props), "Save reviewed checkpoint").props.onClick();
  render({ ...props, draft: { text: "changed", revision: 2 } });
  confirm("{}");
  await settle();
  assert.deepEqual(calls, []);
});
