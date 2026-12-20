import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, key => {
    if (!(key in deps)) throw new Error("Unexpected dependency " + key); return deps[key];
  });
  return module.exports;
}
const limits = load("screen-image-limits");
const png = load("screen-png-readback", { "./screen-image-limits": limits });
const regions = load("screen-png-region-check", { "./screen-image-limits": limits, "./screen-png-readback": png });
const compare = load("screen-png-compare", { "./screen-image-limits": limits, "./screen-png-readback": png, "./screen-png-region-check": regions });
const { compareRetainedScreenImages: check } = load("screen-original-comparison", {
  "./screen-image-limits": limits, "./screen-png-region-check": regions, "./screen-png-compare": compare,
});
const { ScreenImageHistory } = load("screen-image-history");
const image = (url, width = 2, height = 1) => ({ blob: new Blob([url]), url, width, height });
const original = image("original"), transformed = image("transformed"), released = [];
const history = new ScreenImageHistory(url => released.push(url));
assert.equal(history.getOriginal(), null);
history.acceptCrop(original);
assert.equal(history.getOriginal(), original);
history.acceptCrop(transformed);
assert.equal(history.getOriginal(), original);
assert.deepEqual(released, ["transformed"]);
assert.equal(history.discardOriginal("current"), true);
assert.equal(history.getOriginal(), null);
history.acceptCrop(image("later"));
assert.equal(history.getOriginal(), null);
assert.deepEqual(released, ["transformed", "original", "later"]);
const before = new Uint8ClampedArray([0,0,0,255, 1,1,1,255]);
const after = new Uint8ClampedArray([9,0,0,255, 1,1,1,255]);
const decode = async blob => blob === original.blob ? before : after;
assert.equal((await check(original, transformed, () => true, decode)).changed, 1);
await assert.rejects(check(original, image("small", 1, 1), () => true, decode), /dimensions/);
let calls = 0, current = true;
await assert.rejects(check(original, transformed, () => current, async () => { calls++; current = false; return before; }), /revision changed/);
assert.equal(calls, 1);
await assert.rejects(check(original, transformed, () => true, async () => new Uint8ClampedArray(8)), /transparent/);
console.log("Retained screenshot comparison checks passed");
