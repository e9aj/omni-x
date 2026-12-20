import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { deflateSync } from "node:zlib";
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
const { compareScreenPixels: pixels, compareScreenPngs: compare } = load("screen-png-compare", {
  "./screen-image-limits": limits, "./screen-png-readback": png, "./screen-png-region-check": regions,
});
const a = new Uint8ClampedArray([0,0,0,255, 1,1,1,255, 2,2,2,255, 3,3,3,255]);
const b = new Uint8ClampedArray([9,0,0,255, 1,1,1,255, 2,2,2,255, 3,4,3,255]);
const region = { left: 0, top: 0, width: 1, height: 1 };
assert.deepEqual(pixels(a, b, 2, 2, region), { width: 2, height: 2, changed: 2, total: 4,
  bounds: { left: 0, top: 0, width: 2, height: 2 }, region, inside: 1, outside: 1 });
assert.equal(pixels(a, a, 2, 2).bounds, null);
assert.equal(pixels(a, b, 2, 2).inside, null);
assert.throws(() => pixels(a, b, 2, 2, { ...region, width: 3 }));
assert.throws(() => pixels(a, new Uint8ClampedArray([0,0,0,0]), 1, 1));
assert.throws(() => pixels(new Uint8ClampedArray([0,0,0,0]), new Uint8ClampedArray([0,0,0,255]), 1, 1), /transparent/);
function chunk(kind, data = Buffer.alloc(0)) {
  const payload = Buffer.concat([Buffer.from(kind), data]);
  let crc = 0xffffffff;
  for (const byte of payload) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
  }
  const length = Buffer.alloc(4), checksum = Buffer.alloc(4);
  length.writeUInt32BE(data.length); checksum.writeUInt32BE((crc ^ 0xffffffff) >>> 0);
  return Buffer.concat([length, payload, checksum]);
}
function image(width = 2, height = 2, extra = false) {
  const header = Buffer.alloc(13); header.writeUInt32BE(width); header.writeUInt32BE(height, 4); header[8] = 8; header[9] = 6;
  return new Blob([Buffer.from([137,80,78,71,13,10,26,10]), chunk("IHDR", header),
    ...(extra ? [chunk("tEXt", Buffer.from("private"))] : []), chunk("IDAT", deflateSync(Buffer.from([0]))), chunk("IEND")]);
}
const first = image(), second = image();
let decodes = 0;
const decode = async blob => { decodes++; return blob === first ? a : b; };
assert.equal((await compare(first, second, region, decode)).changed, 2);
await assert.rejects(compare(first, image(1, 2), null, decode), /dimensions/);
await assert.rejects(compare(first, image(2, 2, true), null, decode), /metadata/);
assert.equal(decodes, 2);
console.log("Screen PNG comparison checks passed");
