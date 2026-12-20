import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function harness(invoke, confirmPortableSkill) {
  const source = readFileSync(new URL("./SkillPortableExport.tsx", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  const slots = [];
  let cursor = 0;
  const react = {
    useState(initial) {
      const index = cursor++;
      if (!(index in slots)) slots[index] = initial;
      return [slots[index], value => { slots[index] = value; }];
    },
    useRef(initial) { const index = cursor++; return slots[index] ??= { current: initial }; },
    useEffect() {},
  };
  const jsx = (type, props) => ({ type, props });
  const dependencies = {
    react, "react/jsx-runtime": { jsx, jsxs: jsx }, "@tauri-apps/api/core": { invoke },
    "./portable-skill": { portableSkillSnapshot: async value => value, confirmPortableSkill },
  };
  const module = { exports: {} };
  new Function("module", "exports", "require", compiled)(module, module.exports, name => {
    if (name in dependencies) return dependencies[name];
    throw new Error(`Unexpected dependency ${name}`);
  });
  return () => { cursor = 0; return module.exports.default({ name: "notes-review", connected: true }); };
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
const snapshot = { name: "notes-review", content: "exact reviewed text", manifestSha256: "a", fileSha256: "b" };

test("native save requires consent and a fresh matching snapshot, and handles cancellation", async () => {
  const calls = [];
  const render = harness(async (command, args) => {
    calls.push([command, args]);
    return command === "backend_skill_inspect" ? snapshot : false;
  }, (a, b) => assert.deepEqual(a, b));
  button(render(), "Review portable SKILL.md").props.onClick();
  await settle();
  assert.equal(button(render(), "Save reviewed SKILL.md").props.disabled, true);
  checkbox(render()).props.onChange({ target: { checked: true } });
  button(render(), "Save reviewed SKILL.md").props.onClick();
  await settle();
  assert.deepEqual(calls, [
    ["backend_skill_inspect", { name: "notes-review" }],
    ["backend_skill_inspect", { name: "notes-review" }],
    ["save_reviewed_skill_markdown", { name: "notes-review", text: snapshot.content }],
  ]);
  assert.ok(find(render(), item => item.props?.children === "Save cancelled. No file was created."));
  assert.equal(checkbox(render()).props.checked, false);
});

test("changed content cannot reach the native save dialog", async () => {
  const calls = [];
  let reads = 0;
  const render = harness(async command => {
    calls.push(command);
    return ++reads === 1 ? snapshot : { ...snapshot, content: "changed" };
  }, (a, b) => { if (a.content !== b.content) throw new Error("changed"); });
  button(render(), "Review portable SKILL.md").props.onClick();
  await settle();
  checkbox(render()).props.onChange({ target: { checked: true } });
  button(render(), "Save reviewed SKILL.md").props.onClick();
  await settle();
  assert.deepEqual(calls, ["backend_skill_inspect", "backend_skill_inspect"]);
  assert.equal(button(render(), "Save reviewed SKILL.md"), undefined);
});
