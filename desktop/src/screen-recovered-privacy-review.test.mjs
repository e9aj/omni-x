import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

test("recovered privacy review requires explicit local check, preview and consent", () => {
  const source = readFileSync(new URL("./ScreenRecoveredPrivacyReview.tsx", import.meta.url), "utf8");
  const journey = readFileSync(new URL("./ScreenRecoveredTextReview.tsx", import.meta.url), "utf8");
  assert.match(journey, /<ScreenRecoveredPrivacyReview text=\{draft\.text\}/);
  assert.match(source, /preview\?\.sourceText === text/);
  assert.match(source, /preview\.imageRevision === revision/);
  assert.match(source, /disabled=\{!consent\}/);
  assert.match(source, /!disabled && consent && reviewed/);
  assert.match(source, /\[text, revision, identity\]/);
});

test("recovered privacy review applies only the consented current preview", () => {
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
  const redaction = load("screen-redaction.ts");
  const scan = load("screen-sensitive-scan.ts", { "./screen-redaction.ts": redaction });
  const slots = [];
  let cursor = 0;
  const react = {
    useState(initial) {
      const index = cursor++;
      if (!(index in slots)) slots[index] = initial;
      return [slots[index], value => { slots[index] = value; }];
    },
    useEffect() {},
  };
  const jsx = (type, props) => ({ type, props });
  const Component = load("ScreenRecoveredPrivacyReview.tsx", {
    react, "react/jsx-runtime": { jsx, jsxs: jsx }, "./screen-redaction": redaction,
    "./screen-sensitive-scan": scan,
  }).default;
  let applied = "";
  let props = { text: "Contact person@example.org", revision: 1, checkpointSha256: "a".repeat(64),
    disabled: false, onApply: text => { applied = text; } };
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
  button(render(), "Check recovered text").props.onClick();
  let tree = render();
  const boxes = all(tree, node => node.type === "input" && node.props.type === "checkbox");
  boxes[0].props.onChange({ target: { checked: true } });
  button(render(), "Preview selected redactions").props.onClick();
  tree = render();
  assert.equal(button(tree, "Apply to recovered draft").props.disabled, true);
  all(tree, node => node.type === "input" && node.props.type === "checkbox").at(-1).props.onChange({ target: { checked: true } });
  const apply = button(render(), "Apply to recovered draft");
  assert.equal(apply.props.disabled, false);
  props = { ...props, text: "Changed text", revision: 2 };
  assert.equal(button(render(), "Apply to recovered draft"), undefined);
  props = { ...props, text: "Email other@example.org", revision: 2 };
  button(render(), "Check recovered text").props.onClick();
  all(render(), node => node.type === "input" && node.props.type === "checkbox")[0].props.onChange({ target: { checked: true } });
  button(render(), "Preview selected redactions").props.onClick();
  all(render(), node => node.type === "input" && node.props.type === "checkbox").at(-1).props.onChange({ target: { checked: true } });
  button(render(), "Apply to recovered draft").props.onClick();
  assert.equal(applied, "Email [REDACTED]");
});
