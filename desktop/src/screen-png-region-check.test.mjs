import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { deflateSync } from "node:zlib";
import ts from "typescript";
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected dependency ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const limits = load("screen-image-limits");
const readback = load("screen-png-readback", { "./screen-image-limits": limits });
const { countScreenBlackPixels: count, checkedScreenPixelRegions: validate, checkScreenPngRegions: check,
  screenRegionFromDisplay: drag } = load("screen-png-region-check", {
    "./screen-image-limits": limits, "./screen-png-readback": readback,
  });
const region = { left: 0, top: 0, width: 2, height: 1 };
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
function png() {
  const header = Buffer.alloc(13); header.writeUInt32BE(2); header.writeUInt32BE(1, 4); header[8] = 8; header[9] = 6;
  return new Blob([Buffer.from([137,80,78,71,13,10,26,10]), chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.from([0, 0,0,0,255, 0,0,0,0]))), chunk("IEND")]);
}
test("counts only exact opaque black pixels and verifies PNG structure first", async () => {
  const pixels = new Uint8ClampedArray([0,0,0,255, 0,0,0,0]);
  assert.deepEqual(count(pixels, 2, 1, [region]), [{ region, black: 1, total: 2 }]);
  const result = await check(png(), [region], async () => pixels);
  assert.equal(result.regions[0].black, 1);
  await assert.rejects(check(new Blob(["not png"]), [region], async () => pixels));
  assert.throws(() => count(pixels.subarray(0, 4), 2, 1, [region]));
});
test("rejects invalid regions and maps scaled display drags to whole pixels", () => {
  for (const regions of [[], [region, region], [{ ...region, left: -1 }], [{ ...region, width: 3 }], [{ ...region, extra: true }]]) {
    assert.throws(() => validate(regions, 2, 1));
  }
  assert.deepEqual(drag(25, 25, 75, 75, 100, 100, 200, 100), { left: 50, top: 25, width: 100, height: 50 });
  assert.deepEqual(drag(100, 100, -10, -10, 100, 100, 200, 100), { left: 0, top: 0, width: 200, height: 100 });
  assert.equal(drag(0, 0, 1, 1, 100, 100, 200, 100), null);
});
