import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./local-html-review.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { parseLocalHtmlReview: parse } = module.exports;
const valid = { source_sha256: "a".repeat(64), source_bytes: 100, text: "Visible", text_limited: false,
  outline: [{ type: "heading", label: "Guide", level: 1 }, { type: "link", label: "Reference" }],
  outline_limited: false, forms: [{ controls: [{ type: "password", required: true, disabled: false }] }], forms_limited: false };
assert.equal(parse(valid), valid);
for (const invalid of [null, { ...valid, source_sha256: "bad" }, { ...valid, source_bytes: 1_000_001 },
  { ...valid, text: "x".repeat(40_001) }, { ...valid, outline: [{ type: "heading", label: "x", level: 7 }] },
  { ...valid, forms: [{ controls: Array(101).fill(valid.forms[0].controls[0]) }] }]) assert.throws(() => parse(invalid));
console.log("local HTML review checks passed");
