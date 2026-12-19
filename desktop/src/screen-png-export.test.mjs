import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./screen-png-export.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { stripScreenPngMetadata, screenExportSourceMatches, encodeReviewedScreenPng } = module.exports;

function chunk(kind, data = []) {
  const payload = Buffer.concat([Buffer.from(kind), Buffer.from(data)]);
  let crc = 0xffffffff;
  for (const byte of payload) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
  }
  const length = Buffer.alloc(4), checksum = Buffer.alloc(4);
  length.writeUInt32BE(data.length); checksum.writeUInt32BE((crc ^ 0xffffffff) >>> 0);
  return Buffer.concat([length, payload, checksum]);
}
function png(withMetadata = false, width = 1, height = 1) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width); header.writeUInt32BE(height, 4); header[8] = 8; header[9] = 6;
  return Buffer.concat([
    Buffer.from([137,80,78,71,13,10,26,10]), chunk("IHDR", header),
    ...(withMetadata ? [chunk("tEXt", Buffer.from("private metadata"))] : []),
    chunk("IDAT", [0x78, 0x9c, 0]), chunk("IEND"),
  ]);
}

test("strips ancillary metadata and rejects incomplete or unsupported PNGs", async () => {
  const cleaned = await stripScreenPngMetadata(new Blob([png(true)]));
  assert.deepEqual(Buffer.from(await cleaned.arrayBuffer()), png());
  await assert.rejects(stripScreenPngMetadata(new Blob([png().subarray(0, -1)])));
  await assert.rejects(stripScreenPngMetadata(new Blob([png(false, 2001, 1000)])));
  await assert.rejects(stripScreenPngMetadata(new Blob([Buffer.concat([png(), Buffer.from([0])])])));
});

test("preview identity binds the exact blob, revision and dimensions", () => {
  const original = { blob: new Blob(["a"]), revision: 2, width: 1, height: 1 };
  assert.equal(screenExportSourceMatches(original, { ...original }), true);
  for (const change of [{ blob: new Blob(["a"]) }, { revision: 3 }, { width: 2 }, { height: 2 }]) {
    assert.equal(screenExportSourceMatches(original, { ...original, ...change }), false);
  }
  assert.equal(screenExportSourceMatches(original, null), false);
});

test("re-encodes on an opaque canvas and closes the bitmap on success and failure", async () => {
  const oldDocument = globalThis.document, oldBitmap = globalThis.createImageBitmap;
  const calls = [];
  let closed = 0;
  const bitmap = { width: 1, height: 1, close: () => closed++ };
  const context = { fillStyle: "", fillRect: (...args) => calls.push(["fill", ...args]), drawImage: (...args) => calls.push(["draw", ...args]) };
  const canvas = { getContext: () => context, toBlob: (callback, type) => { calls.push(["encode", type]); callback(new Blob([png(true)])); } };
  globalThis.document = { createElement: (tag) => { assert.equal(tag, "canvas"); return canvas; } };
  globalThis.createImageBitmap = async () => bitmap;
  try {
    const input = { blob: new Blob(["image"]), revision: 1, width: 1, height: 1 };
    const result = await encodeReviewedScreenPng(input);
    assert.equal(context.fillStyle, "#ffffff");
    assert.deepEqual(calls.map((entry) => entry[0]), ["fill", "draw", "encode"]);
    assert.deepEqual(Buffer.from(await result.arrayBuffer()), png());
    assert.equal(closed, 1);
    await assert.rejects(encodeReviewedScreenPng({ ...input, width: 2 }));
    assert.equal(closed, 2);
  } finally {
    globalThis.document = oldDocument; globalThis.createImageBitmap = oldBitmap;
  }
});
