import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import ts from "typescript";

const require = createRequire(import.meta.url);
const { renderToStaticMarkup } = require("react-dom/server");
const { createElement } = require("react");
const source = readFileSync(new URL("./NemotronModelReview.tsx", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
} }).outputText;
const module = { exports: {} };
new Function("module", "exports", "require", code)(module, module.exports, require);
const Review = module.exports.default;
const hosted = renderToStaticMarkup(createElement(Review, { local: false }));
const local = renderToStaticMarkup(createElement(Review, { local: true }));
assert.match(hosted, /prohibit confidential, controlled or sensitive data/);
assert.match(hosted, /improve its services and models/);
assert.match(hosted, /account pricing are unverified/);
assert.doesNotMatch(local, /prohibit confidential, controlled or sensitive data/);
assert.match(local, /does not verify the model/);
console.log("Nemotron model terms review checks passed");
