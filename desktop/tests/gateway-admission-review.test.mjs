import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  let source;
  for (const ext of [".tsx", ".ts"]) {
    try { source = readFileSync(new URL(`../src/${name}${ext}`, import.meta.url), "utf8"); break; } catch {}
  }
  if (!source) throw Error("Missing local module");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports);
  return module.exports;
}
const { parseGatewayAdmission } = load("gateway-admission-review");
const View = load("GatewayAdmissionReview").default;
const snapshot = { provider: "omniroute", selected: "chosen", saved_free: true,
  status: "advertised_free", alternatives: ["other"], alternatives_truncated: false, inference_requested: false };
const render = (value, selected = "chosen") => renderToStaticMarkup(React.createElement(View, { snapshot: value, selected }));

test("shows current catalogue and saved routing evidence without executing inference", () => {
  const html = render(snapshot);
  assert.match(html, /uniquely advertises/);
  assert.match(html, /saved routing list includes/);
  assert.match(html, /not a billing guarantee/);
  assert.match(html, /<code>other<\/code>/);
  assert.match(html, /no inference request/);
  assert.doesNotMatch(render(snapshot, "changed"), /uniquely advertises/);
  assert.match(render({ ...snapshot, status: "authentication_required", alternatives: [] }), /requires authentication/);
  assert.match(render({ ...snapshot, status: "ambiguous", saved_free: false }), /appears more than once/);
});

test("invalid and inconsistent evidence fails closed", () => {
  for (const change of [{ provider: "nvidia" }, { inference_requested: true }, { status: "unknown" },
    { selected: "" }, { alternatives: ["chosen"] }, { alternatives: ["a", "a"] },
    { alternatives: ["bad\nname"] }, { alternatives: Array(21).fill("a") }, { saved_free: 1 }]) {
    assert.equal(parseGatewayAdmission({ ...snapshot, ...change }), undefined);
    assert.match(render({ ...snapshot, ...change }), /out of date/);
  }
});
