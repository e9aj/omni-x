import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { deflateSync, inflateSync } from "node:zlib";
import ts from "typescript";

function load(name, dependencies = {}, extension = "ts") {
  const source = readFileSync(new URL(`./${name}.${extension}`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected dependency ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const limits = load("screen-image-limits");
const readback = load("screen-png-readback", { "./screen-image-limits": limits });
const regions = load("screen-png-region-check", { "./screen-image-limits": limits, "./screen-png-readback": readback });
const redaction = load("screen-image-redaction");
const pngExport = load("screen-png-export");
const { preparePreciseScreenRedaction: prepare } = load("screen-png-precise-redaction", {
  "./screen-image-redaction": redaction, "./screen-png-readback": readback,
  "./screen-png-region-check": regions, "./screen-png-export": pngExport,
});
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
function png(pixels, width = 2, height = 1) {
  const header = Buffer.alloc(13); header.writeUInt32BE(width); header.writeUInt32BE(height, 4);
  header[8] = 8; header[9] = 6;
  const rows = [];
  for (let y = 0; y < height; y++) rows.push(Buffer.from([0]), Buffer.from(pixels.slice(y * width * 4, (y + 1) * width * 4)));
  return new Blob([Buffer.from([137,80,78,71,13,10,26,10]), chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.concat(rows))), chunk("IEND")], { type: "image/png" });
}
async function decode(blob, width, height) {
  const bytes = Buffer.from(await blob.arrayBuffer());
  const parts = [];
  for (let offset = 8; offset < bytes.length;) {
    const length = bytes.readUInt32BE(offset), kind = bytes.toString("ascii", offset + 4, offset + 8);
    if (kind === "IDAT") parts.push(bytes.subarray(offset + 8, offset + 8 + length));
    offset += length + 12;
  }
  const raw = inflateSync(Buffer.concat(parts)), pixels = [];
  for (let y = 0; y < height; y++) {
    const start = y * (width * 4 + 1);
    assert.equal(raw[start], 0);
    pixels.push(...raw.subarray(start + 1, start + 1 + width * 4));
  }
  return new Uint8ClampedArray(pixels);
}
const region = { left: 0, top: 0, width: 1, height: 1 };
test("creates a verified new opaque PNG and preserves source bytes", async () => {
  const source = png([220, 10, 20, 255, 0, 0, 0, 0]);
  const original = Buffer.from(await source.arrayBuffer());
  const result = await prepare(source, [region], decode, async (pixels, w, h) => png(pixels, w, h));
  assert.deepEqual([...await decode(result.blob, 2, 1)], [0, 0, 0, 255, 255, 255, 255, 255]);
  assert.deepEqual(Buffer.from(await source.arrayBuffer()), original);
  assert.deepEqual(result.regions, [region]);
});
test("rejects invalid regions, changed dimensions, transparency and unredacted output", async () => {
  const source = png([1, 2, 3, 255, 4, 5, 6, 255]);
  const encode = async (pixels, w, h) => png(pixels, w, h);
  await assert.rejects(prepare(source, [{ ...region, width: 3 }], decode, encode));
  await assert.rejects(prepare(new Blob(["invalid"]), [region], decode, encode));
  await assert.rejects(prepare(source, [region], decode, async () => png([0,0,0,255], 1, 1)));
  await assert.rejects(prepare(source, [region], decode, async () => png([0,0,0,255, 0,0,0,0])));
  await assert.rejects(prepare(source, [region], decode, async () => png([0,0,0,255, 9,9,9,255])));
  await assert.rejects(prepare(source, [region], decode, async () => source));
});

test("review requires consent and rejects a changed source before saving", async () => {
  const slots = [], calls = [];
  let cursor = 0, effects = [];
  const react = {
    useState(initial) {
      const i = cursor++; if (!(i in slots)) slots[i] = initial;
      return [slots[i], value => { slots[i] = value; }];
    },
    useRef(initial) { const i = cursor++; if (!(i in slots)) slots[i] = { current: initial }; return slots[i]; },
    useEffect(effect, deps) {
      const i = cursor++, old = slots[i];
      if (!old || deps.some((value, j) => value !== old.deps[j])) {
        effects.push(() => { old?.cleanup?.(); slots[i] = { deps, cleanup: effect() }; });
      }
    },
  };
  const jsx = (type, props) => ({ type, props });
  const source = png([1,2,3,255, 4,5,6,255]);
  const reviewed = [{ region, black: 0, total: 1 }];
  let props = { source, reviewed, disabled: false };
  const component = load("ScreenPngPreciseRedaction", {
    react, "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") },
    "@tauri-apps/api/core": { invoke: async (...args) => { calls.push(args); return true; } },
    "./screen-png-precise-redaction": { preparePreciseScreenRedaction: async () => ({ blob: source, width: 2, height: 1, regions: [region] }) },
  }, "tsx").default;
  function render() {
    cursor = 0; effects = [];
    const tree = component(props); effects.forEach(run => run()); return tree;
  }
  function find(tree, predicate) {
    if (Array.isArray(tree)) return tree.map(item => find(item, predicate)).find(Boolean);
    if (!tree || typeof tree !== "object") return undefined;
    return predicate(tree) ? tree : find(tree.props?.children, predicate);
  }
  const button = label => find(render(), node => node.type === "button" && node.props.children === label)?.props;
  const settle = () => new Promise(resolve => setImmediate(resolve));
  button("Prepare exact redacted PNG").onClick(); await settle();
  assert.equal(button("Save redacted PNG as a new file").disabled, true);
  find(render(), node => node.type === "input" && node.props.type === "checkbox").props.onChange({ target: { checked: true } });
  const staleSave = button("Save redacted PNG as a new file").onClick;
  props = { ...props, source: new Blob(["changed"]) }; render();
  staleSave(); await settle();
  assert.equal(calls.length, 0);
  props = { ...props, source }; render();
  button("Prepare exact redacted PNG").onClick(); await settle(); render();
  find(render(), node => node.type === "input" && node.props.type === "checkbox").props.onChange({ target: { checked: true } });
  button("Save redacted PNG as a new file").onClick(); await settle();
  assert.equal(calls.length, 1); assert.equal(calls[0][0], "save_reviewed_screen_png");
});
