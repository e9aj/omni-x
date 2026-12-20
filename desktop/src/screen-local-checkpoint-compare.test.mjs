import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";
globalThis.crypto ??= webcrypto;
function load(name, deps = {}) {
  const src = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const mod = { exports: {} };
  new Function("module", "exports", "require", js)(mod, mod.exports, name => {
    if (!(name in deps)) throw new Error(`Unexpected dependency ${name}`);
    return deps[name];
  });
  return mod.exports;
}
const redaction = load("screen-redaction");
const scan = load("screen-sensitive-scan", { "./screen-redaction.ts": redaction });
const checkpoint = load("screen-text-checkpoint", { "./screen-sensitive-scan.ts": scan });
const comparison = load("screen-text-comparison");
const handoff = load("screen-checkpoint-comparison", { "./screen-text-comparison": comparison, "./screen-text-checkpoint": checkpoint });
test("two locally recovered checkpoints support reviewed changes and reject stale snapshots", async () => {
  const read = async text => checkpoint.readScreenTextCheckpoint(new TextEncoder().encode(JSON.stringify(await checkpoint.createScreenTextCheckpoint(text))));
  const a = await read("First line\nOld line");
  const b = await read("First line\nNew line");
  const diff = comparison.compareScreenText(a.text, b.text);
  const indices = diff.changes.map((_, i) => i);
  const selected = handoff.prepareCheckpointChanges(diff, a.text, b.text, indices);
  assert.equal(handoff.confirmCheckpointChanges(selected, diff, a.text, b.text, indices), true);
  assert.equal(handoff.confirmCheckpointChanges(selected, diff, a.text, "Changed", indices), false);
  assert.match(selected.report, /New line/);
});
