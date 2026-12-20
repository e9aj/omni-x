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
const { createScreenPngReceipt: create, readScreenPngReceipt: read, verifyScreenPngReceipt: verify } =
  load("screen-png-receipt", { "./screen-image-limits": limits, "./screen-png-readback": readback });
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
  const header = Buffer.alloc(13); header.writeUInt32BE(1); header.writeUInt32BE(1, 4); header[8] = 8; header[9] = 6;
  return new Blob([Buffer.from([137,80,78,71,13,10,26,10]), chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.from([0, colour, 34, 56, 255]))), chunk("IEND")]);
}
const decode = async () => {};
test("portable receipt contains only bounded metadata and matches exact PNG bytes", async () => {
  const png = image(12), receipt = await create(png);
  assert.deepEqual(Object.keys(receipt).sort(), ["bytes", "format", "height", "sha256", "version", "width"]);
  assert.match(receipt.sha256, /^[a-f0-9]{64}$/);
  const restored = await read(new Blob([JSON.stringify(receipt)]));
  assert.deepEqual(restored, receipt);
  assert.equal(await verify(png, restored, async (blob, ref) => readback.verifyScreenPngReadback(blob, ref, decode)), true);
  assert.equal(await verify(image(13), restored, async (blob, ref) => readback.verifyScreenPngReadback(blob, ref, decode)), false);
  assert.equal(await verify(png, { ...restored, sha256: "0".repeat(64) }, async (blob, ref) => readback.verifyScreenPngReadback(blob, ref, decode)), false);
});
test("rejects malformed, oversized, extra metadata and unsupported receipts", async () => {
  const receipt = await create(image(12));
  for (const value of [{ ...receipt, path: "private.png" }, { ...receipt, version: 2 },
    { ...receipt, width: 2_000_001 }, { ...receipt, bytes: -1 }, { ...receipt, sha256: "invalid" }]) {
    await assert.rejects(read(new Blob([JSON.stringify(value)])));
  }
  await assert.rejects(read(new Blob([new Uint8Array([0xff])])));
  await assert.rejects(read(new Blob(["x".repeat(2049)])));
  await assert.rejects(create(new Blob(["not a PNG"])));
});
