import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./meeting-json-save.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;

function setup(invoke) {
  const module = { exports: {} };
  const react = { useRef: value => ({ current: value }), useState: value => [value, () => {}] };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (key === "react") return react;
    if (key === "@tauri-apps/api/core") return { invoke };
    throw new Error("Unexpected dependency");
  });
  return module.exports.useMeetingJsonSave();
}

test("native save receives only exact JSON and rejects concurrent attempts", async () => {
  let finish;
  const calls = [];
  const { save } = setup((...args) => {
    calls.push(args);
    return new Promise(resolve => { finish = resolve; });
  });
  const json = '{"format":"synthetic"}';
  const pending = save(json);
  assert.equal(await save("other"), undefined);
  assert.deepEqual(calls, [["save_reviewed_meeting_json", { json }]]);
  finish(true);
  assert.equal(await pending, true);
});

test("oversized input and native errors leave the save guard reusable", async () => {
  let calls = 0;
  const { save } = setup(async () => {
    if (++calls === 1) throw new Error("Synthetic failure");
    return false;
  });
  await assert.rejects(save("😀".repeat(40_000)));
  assert.equal(calls, 0);
  await assert.rejects(save("{}"));
  assert.equal(await save("{}"), false);
  assert.equal(calls, 2);
});
