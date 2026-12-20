import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(file, dependencies = {}) {
  const source = readFileSync(new URL(file, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, name => {
    if (!(name in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[name];
  });
  return module.exports;
}
const review = load("./local-html-review.ts");
const { reviewLocalHtmlChanges } = load("./local-html-change.ts", { "./local-html-review": review });
const original = { source_sha256: "a".repeat(64), source_bytes: 100, text: "A😀old Z", text_limited: false,
  outline: [{ type: "heading", label: "A", level: 1 }, { type: "link", label: "B" }], outline_limited: false,
  forms: [{ controls: [{ type: "text", required: false, disabled: false }] }], forms_limited: false };
const updated = { ...original, source_sha256: "b".repeat(64), text: "A😀new Z",
  outline: [...original.outline, { type: "link", label: "B" }],
  forms: [{ controls: [{ type: "text", required: true, disabled: false }] }], text_limited: true };
const changes = reviewLocalHtmlChanges(original, updated);
assert.deepEqual(changes.text, { before: ["o", "l", "d"], after: ["n", "e", "w"], prefix: 2, suffix: 2,
  beforeOmitted: 0, afterOmitted: 0 });
assert.deepEqual(changes.textContext, { preceding: "A😀", following: " Z" });
assert.deepEqual(changes.outline.after, ["Link label: B"]);
assert.deepEqual(changes.forms.before, ["Form 1: text"]);
assert.deepEqual(changes.forms.after, ["Form 1: text (required)"]);
assert.equal(changes.limitsChanged, true);
assert.deepEqual(reviewLocalHtmlChanges(original, { ...original, source_sha256: "b".repeat(64) }),
  { text: null, textContext: null, outline: null, forms: null, limitsChanged: false });
const long = reviewLocalHtmlChanges({ ...original, text: "a".repeat(2000) }, { ...updated, text: "b".repeat(2100) }).text;
assert.equal(long.before.length, 800); assert.equal(long.after.length, 800);
assert.equal(long.beforeOmitted, 1200); assert.equal(long.afterOmitted, 1300);
assert.throws(() => reviewLocalHtmlChanges(original, { ...updated, forms: null }));
console.log("Local HTML bounded change review checks passed");
