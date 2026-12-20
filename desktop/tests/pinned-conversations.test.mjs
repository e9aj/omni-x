import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { performance } from "node:perf_hooks";
import ts from "typescript";

const source = readFileSync(new URL("../src/pinned-conversations.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", compiled)(module, module.exports);
const { readPinnedConversations: read, savePinnedConversations: save } = module.exports;
const key = "omnix-pinned-conversations";

function storage(initial = null) {
  let value = initial;
  const writes = [];
  return { writes, getItem(name) { assert.equal(name, key); return value; },
    setItem(name, next) { assert.equal(name, key); writes.push(next); value = next; },
    replace(next) { value = next; } };
}

test("startup reads never rewrite valid, absent or invalid pin data", () => {
  for (const value of [null, '["a","b"]', "invalid", '["a","a"]', '[""]', "x".repeat(32769)]) {
    const store = storage(value);
    const result = read(() => store);
    assert.equal(Boolean(result), value === null || value === '["a","b"]');
    assert.deepEqual(store.writes, []);
  }
  assert.equal(read(() => { throw Error("denied"); }), null);
});

test("explicit edits compare the exact prior value and verify readback", () => {
  const store = storage('["a"]');
  const original = read(() => store);
  assert.deepEqual(save(() => store, original, ["a", "b"]), { ids: ["a", "b"], source: '["a","b"]' });
  store.replace('["other-window"]');
  assert.equal(save(() => store, original, ["a", "c"]), null);
  assert.deepEqual(store.writes, ['["a","b"]']);
  const current = read(() => store);
  assert.equal(save(() => store, current, ["a", "a"]), null);
  assert.equal(save(() => store, current, Array.from({ length: 201 }, (_, i) => String(i))), null);
  store.setItem = () => { throw Error("denied"); };
  assert.equal(save(() => store, current, ["a"]), null);
  store.setItem = () => {};
  assert.equal(save(() => store, current, ["a"]), null);
});

test("unchanged edits avoid a storage write and oversized encodings fail closed", () => {
  const store = storage('["a"]');
  const current = read(() => store);
  assert.deepEqual(save(() => store, current, ["a"]), current);
  assert.equal(save(() => store, current, Array.from({ length: 200 }, (_, i) => "\\".repeat(120) + i)), null);
  assert.deepEqual(store.writes, []);
});

test("startup avoids the former unconditional pinned-storage write", () => {
  const store = storage('["a","b"]');
  const current = read(() => store);
  assert.deepEqual(current.ids, ["a", "b"]);
  assert.equal(store.writes.length, 0);
  if (process.env.OMNIX_PINNED_COMPARE === "1") {
    // Synthetic in-memory storage only. This does not measure WebView startup.
    const samples = { previous: [], current: [] };
    for (let i = 0; i < 12; i++) for (const mode of i % 2 ? ["current", "previous"] : ["previous", "current"]) {
      const target = storage('["a","b"]');
      const start = performance.now();
      for (let j = 0; j < 10000; j++) {
        const loaded = read(() => target);
        if (mode === "previous") target.setItem(key, JSON.stringify(loaded.ids));
      }
      assert.equal(target.writes.length, mode === "previous" ? 10000 : 0);
      if (i >= 2) samples[mode].push(performance.now() - start);
    }
    for (const mode of ["previous", "current"]) {
      const sorted = samples[mode].sort((a, b) => a - b);
      console.log(`${mode}: synthetic median ${((sorted[4] + sorted[5]) / 2).toFixed(2)} ms / 10000 reads, ${mode === "previous" ? 10000 : 0} writes`);
    }
  }
});
