import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./startup-frame.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const mod = { exports: {} };
new Function("module", "exports", js)(mod, mod.exports);
const { scheduleDeferredWorkspaceWork } = mod.exports;

test("optional work waits for a frame and a subsequent task", () => {
  let frame, timer, runs = 0;
  scheduleDeferredWorkspaceWork(cb => { frame = cb; return 1; }, () => {},
    cb => { timer = cb; return 2; }, () => {}, () => { runs++; });
  assert.equal(runs, 0);
  assert.equal(timer, undefined);
  frame(0);
  assert.equal(runs, 0);
  timer(); timer();
  assert.equal(runs, 1);
});

test("cleanup prevents work even when a scheduled callback arrives late", () => {
  let frame, timer, runs = 0;
  const cancelled = [];
  const stop = scheduleDeferredWorkspaceWork(cb => { frame = cb; return 1; }, id => cancelled.push(id),
    cb => { timer = cb; return 2; }, id => cancelled.push(id), () => { runs++; });
  frame(0); stop(); timer();
  assert.equal(runs, 0);
  assert.deepEqual(cancelled, [1, 2]);
});

test("frame failure still schedules optional work", () => {
  let timer, runs = 0;
  scheduleDeferredWorkspaceWork(() => { throw new Error("unavailable"); }, () => {},
    cb => { timer = cb; return 2; }, () => {}, () => { runs++; });
  assert.equal(runs, 0);
  timer();
  assert.equal(runs, 1);
});
