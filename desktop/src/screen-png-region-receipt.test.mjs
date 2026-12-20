import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { deflateSync } from "node:zlib";
import { webcrypto } from "node:crypto";
import ts from "typescript";

globalThis.crypto ??= webcrypto;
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
const imageReceipt = load("screen-png-receipt", { "./screen-image-limits": limits, "./screen-png-readback": readback });
const regions = load("screen-png-region-check", { "./screen-image-limits": limits, "./screen-png-readback": readback });
const receipt = load("screen-png-region-receipt", { "./screen-png-receipt": imageReceipt, "./screen-png-region-check": regions });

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
function image(colour) {
  const header = Buffer.alloc(13); header.writeUInt32BE(20); header.writeUInt32BE(15, 4); header[8] = 8; header[9] = 6;
  const data = Buffer.alloc(15 * (20 * 4 + 1));
  for (let y = 0; y < 15; y++) for (let x = 0; x < 20; x++) {
    const i = y * 81 + 1 + x * 4;
    data[i] = x < 12 ? 0 : colour; data[i + 3] = 255;
  }
  return new Blob([Buffer.from([137,80,78,71,13,10,26,10]), chunk("IHDR", header),
    chunk("IDAT", deflateSync(data)), chunk("IEND")]);
}
const selected = [{ left: 10, top: 11, width: 4, height: 2 }];
const pixels = new Uint8ClampedArray(20 * 15 * 4);
for (let y = 0; y < 15; y++) for (let x = 0; x < 20; x++) {
  const i = (y * 20 + x) * 4; pixels[i] = x < 12 ? 0 : 42; pixels[i + 3] = 255;
}
const decode = async () => pixels;
const check = (blob, bounds) => regions.checkScreenPngRegions(blob, bounds, decode);

test("region coordinate entry accepts multi-digit integers and rejects ambiguous values", () => {
  assert.deepEqual(regions.parseScreenPixelFields({ left: "10", top: "11", width: "24", height: "2" }),
    { left: 10, top: 11, width: 24, height: 2 });
  for (const value of ["1d", "01", "1.5", "-1", "1e2", "", "9007199254740992"]) {
    assert.throws(() => regions.parseScreenPixelFields({ left: value, top: "0", width: "1", height: "1" }));
  }
});

test("receipt round-trips and rechecks exact image and actual pixels before reopening", async () => {
  const png = image(42);
  const checked = await check(png, selected);
  assert.equal(checked.regions[0].black, 4);
  const created = await receipt.createScreenRegionReceipt(png, checked.regions, check);
  assert.deepEqual(Object.keys(created).sort(), ["format", "png", "regions", "version"]);
  const parsed = await receipt.readScreenRegionReceipt(new Blob([JSON.stringify(created)]));
  assert.deepEqual(await receipt.verifyScreenRegionReceipt(png, parsed, check), selected);
  await assert.rejects(receipt.verifyScreenRegionReceipt(image(43), parsed, check), /differs/);
  const falsified = structuredClone(parsed); falsified.regions[0].black = 8;
  await assert.rejects(receipt.verifyScreenRegionReceipt(png, falsified, check), /pixels differ/);
  await assert.rejects(receipt.createScreenRegionReceipt(png, falsified.regions, check), /changed/);
});

test("rejects forged bounds, extra metadata and oversized or malformed receipts", async () => {
  const png = image(42), checked = await check(png, selected);
  const created = await receipt.createScreenRegionReceipt(png, checked.regions, check);
  for (const value of [{ ...created, path: "private.png" }, { ...created, version: 2 },
    { ...created, regions: [{ ...created.regions[0], black: 9 }] },
    { ...created, regions: [{ ...created.regions[0], region: { ...selected[0], left: 19 } }] },
    { ...created, regions: [created.regions[0], created.regions[0]] }]) {
    await assert.rejects(receipt.readScreenRegionReceipt(new Blob([JSON.stringify(value)])));
  }
  await assert.rejects(receipt.readScreenRegionReceipt(new Blob(["x".repeat(8193)])));
  await assert.rejects(receipt.readScreenRegionReceipt(new Blob([new Uint8Array([0xff])])));
});
