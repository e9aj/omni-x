import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", output)(module, module.exports, name => {
    if (!(name in dependencies)) throw new Error(`Unexpected import ${name}`);
    return dependencies[name];
  });
  return module.exports;
}

const limits = load("screen-image-limits");
const { makeScreenImageCheckpoint: make, matchesScreenImageCheckpoint: matches } =
  load("screen-image-checkpoint", { "./screen-image-limits": limits });
const png = text => new Blob([text], { type: "image/png" });
const before = png("before"), after = png("after");
const lineage = { source: "file", crops: 1, redactions: 2, redactedRegions: 3, resizes: 0 };
assert.equal(make(false, before, after, 10, 20, lineage), null);
assert.equal(make(true, before, before, 10, 20, lineage), null);
assert.equal(make(true, before, after, 2001, 1000, lineage), null);
assert.equal(make(true, before, after, 0, 20, lineage), null);
assert.equal(make(true, before, new Blob(["x"]), 10, 20, lineage), null);
assert.equal(make(true, new Blob([new Uint8Array(12_000_001)], { type: "image/png" }), after, 10, 20, lineage), null);
assert.equal(make(true, before, png(""), 10, 20, lineage), null);
const checkpoint = make(true, before, after, 10, 20, lineage);
assert.ok(checkpoint);
assert.equal(matches(checkpoint, after), true);
assert.equal(matches(checkpoint, png("after")), false);
assert.equal(matches(checkpoint, null), false);
assert.deepEqual(checkpoint.lineage, lineage);
lineage.redactions = 9;
assert.equal(checkpoint.lineage.redactions, 2);
assert.equal(make(true, before, after, 10, 20, null).lineage, null);
console.log("Screen image checkpoint checks passed");
