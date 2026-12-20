import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(new URL("../src/offline-recovery.ts", import.meta.url), "utf8");
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { classifyRecoveryCheck, recoveryGuidance } = await import("data:text/javascript;base64," + Buffer.from(javascript).toString("base64"));

test("only an explicit health result establishes connection", () => {
  assert.equal(classifyRecoveryCheck(true), "connected");
  assert.equal(classifyRecoveryCheck(false), "unavailable");
  for (const value of [undefined, null, "true", 1, {}]) assert.equal(classifyRecoveryCheck(value), "unknown");
});

test("recovery guidance preserves drafts and makes no unsupported diagnosis", () => {
  assert.match(recoveryGuidance("unavailable"), /Keep this window open/);
  assert.match(recoveryGuidance("connected"), /Review your draft/);
  assert.match(recoveryGuidance("unknown"), /Try again/);
});
