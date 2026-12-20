import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { deflateSync } from "node:zlib";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected import ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const limits = load("screen-image-limits");
const { inspectScreenPngStructure: inspect, requireOpaqueScreenPixels: opaque, verifyScreenPngReadback: verify } =
  load("screen-png-readback", { "./screen-image-limits": limits });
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
function png({ metadata = false, width = 1 } = {}) {
  const header = Buffer.alloc(13); header.writeUInt32BE(width); header.writeUInt32BE(1, 4); header[8] = 8; header[9] = 6;
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]), chunk("IHDR", header),
    ...(metadata ? [chunk("tEXt", Buffer.from("private"))] : []),
    chunk("IDAT", deflateSync(Buffer.from([0, 12, 34, 56, 255]))), chunk("IEND")]);
}
const image = png();
assert.deepEqual(inspect(image), { width: 1, height: 1 });
assert.throws(() => inspect(png({ metadata: true })));
assert.throws(() => inspect(png({ width: 2_000_001 })));
const corrupt = Buffer.from(image); corrupt[30] ^= 1;
assert.throws(() => inspect(corrupt), /checksum/);
assert.throws(() => inspect(image.subarray(0, -1)));
assert.throws(() => inspect(Buffer.concat([image, Buffer.from([0])])));
opaque(new Uint8ClampedArray([1, 2, 3, 255]));
assert.throws(() => opaque(new Uint8ClampedArray([1, 2, 3, 0])));
let calls = 0;
const decode = async (_blob, width, height) => { calls++; assert.equal(width, 1); assert.equal(height, 1); };
assert.equal((await verify(new Blob([image]), new Blob([image]), decode)).exactMatch, true);
assert.equal((await verify(new Blob([image]), new Blob(["different"]), decode)).exactMatch, false);
assert.equal((await verify(new Blob([image]), null, decode)).exactMatch, null);
await assert.rejects(verify(new Blob([png({ metadata: true })]), null, decode));
assert.equal(calls, 3);
const oldBitmap = globalThis.createImageBitmap, oldDocument = globalThis.document;
let closed = 0, alpha = 255;
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close: () => closed++ });
globalThis.document = { createElement: () => ({ getContext: () => ({
  drawImage: () => {}, getImageData: () => ({ data: new Uint8ClampedArray([12, 34, 56, alpha]) }),
}) }) };
try {
  assert.equal((await verify(new Blob([image]), null)).exactMatch, null);
  alpha = 0;
  await assert.rejects(verify(new Blob([image]), null), /transparent/);
  assert.equal(closed, 2);
} finally { globalThis.createImageBitmap = oldBitmap; globalThis.document = oldDocument; }
console.log("Screen PNG readback structure, opacity and exact-match checks passed");
