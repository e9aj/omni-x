import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

// Exercise the component's reset effect with retained private preview state.
const source = readFileSync(new URL("./ScreenTextHistoryReview.tsx", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
} }).outputText;
const states = ["undo:1", { target: "private" }, "notice", { baseline: "private", current: "text" }, 3];
let cursor = 0;
const effects = [];
const react = {
  useState: () => { const slot = cursor++; return [states[slot], value => { states[slot] = value; }]; },
  useEffect: effect => effects.push(effect),
};
const module = { exports: {} };
new Function("module", "exports", "require", code)(module, module.exports, name => {
  if (name === "react") return react;
  if (name === "react/jsx-runtime") return {};
  if (name === "./screen-text-history-review") return { currentScreenTextHistoryReview: () => null };
  if (name === "./screen-text-comparison") return {};
  throw new Error("Unexpected dependency");
});
assert.equal(module.exports.default({ history: null, revision: 1, text: "text", disabled: false }), null);
for (const effect of effects) effect();
assert.deepEqual(states, ["", null, "", null, 0]);
console.log("Screen history privacy reset checks passed");
