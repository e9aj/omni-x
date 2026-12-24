import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./ScreenTextExcerpt.tsx", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
} }).outputText;
const states = [{ source: "private text", indices: [0] }, { source: "private text", text: "private" }, "notice"];
let cursor = 0;
const effects = [];
const react = {
  useState: () => { const slot = cursor++; return [states[slot], value => { states[slot] = value; }]; },
  useEffect: effect => effects.push(effect),
};
const module = { exports: {} };
new Function("module", "exports", "require", code)(module, module.exports, name => {
  if (name === "react") return react;
  if (name === "./screen-text-excerpt") return { screenExcerptLines: () => [""] };
  if (name === "react/jsx-runtime" || name === "./ScreenTextPassages" || name === "./ScreenMultiRedaction") return {};
  throw new Error("Unexpected dependency");
});
assert.equal(module.exports.default({ source: "", disabled: false }), null);
for (const effect of effects) effect();
assert.deepEqual(states, [{ source: "", indices: [] }, null, ""]);
console.log("Screen excerpt privacy reset checks passed");
