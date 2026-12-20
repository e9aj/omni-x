import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../src/preference-persistence.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", "require", code)(module, module.exports, () => ({}));
const { createPreferenceWriter: writer, encodePreferenceJson: json, encodeOptionalPreferenceJson: optional,
  encodePreferenceString: bool } = module.exports;

function storage(initial = {}) {
  const values = new Map(Object.entries(initial)), calls = [];
  return { values, calls,
    getItem(key) { calls.push(["get", key]); return values.get(key) ?? null; },
    setItem(key, value) { calls.push(["set", key, value]); values.set(key, value); },
    removeItem(key) { calls.push(["remove", key]); values.delete(key); },
  };
}

test("startup skips four unchanged writes and the absent optional removal", () => {
  const store = storage();
  const writers = [
    [writer("profile", { name: "default" }, json, () => store), { name: "default" }],
    [writer("appearance", { theme: "dark" }, json, () => store), { theme: "dark" }],
    [writer("sharing", false, bool, () => store), false],
    [writer("sidebar", false, bool, () => store), false],
    [writer("style", undefined, optional, () => store, true), undefined],
  ];
  for (const [write, value] of writers) write(value);
  assert.deepEqual(store.calls, [["get", "style"]]);
  writers[0][0]({ name: "changed" }); writers[0][0]({ name: "changed" });
  writers[2][0](true);
  assert.deepEqual(store.calls.slice(1), [["set", "profile", '{"name":"changed"}'], ["set", "sharing", "true"]]);
});

test("invalid optional data is removed and failed writes can be retried", () => {
  const store = storage({ style: "invalid" });
  const write = writer("style", undefined, optional, () => store, true);
  write(undefined);
  assert.equal(store.values.has("style"), false);
  const set = store.setItem;
  store.setItem = () => { throw Error("storage unavailable"); };
  assert.throws(() => write({ style: "new" }));
  store.setItem = set;
  write({ style: "new" });
  assert.equal(store.values.get("style"), '{"style":"new"}');
  write(undefined);
  assert.equal(store.values.has("style"), false);
});
