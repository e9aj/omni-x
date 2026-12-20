import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../src/voice-capabilities.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { voiceInputDevices } = module.exports;

test("only bounded, distinct input identities reach the selection control", () => {
  const device = { index: 3, name: "Desk input", hostapi: 2, max_input_channels: 1 };
  assert.deepEqual(voiceInputDevices([device]), [{ index: 3, name: "Desk input", hostapi: 2 }]);
  for (const invalid of [null, [device, device], [{ ...device, hostapi: null }],
    [{ ...device, index: -1 }], [{ ...device, name: "" }], Array(129).fill(device)]) {
    assert.throws(() => voiceInputDevices(invalid));
  }
});
