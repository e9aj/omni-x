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
const message = load("migration-long-message");
const plan = load("migration-long-plan", { "./migration-batch": load("migration-batch"), "./migration-long-message": message });
const sha = "a".repeat(64), id = "private@3";
const fragment = { conversation_id: id, source_sha256: sha, index: 2, offset: 0, total: 8, next_offset: null, role: "user", text: "private!" };
const bytes = text => new TextEncoder().encode(text);
test("long passage plan excludes text and restores only exact source and selected range", async () => {
  const draft = message.previewLongMessageDraft(fragment, 0, 4);
  const encoded = await plan.encodeLongPlan(draft);
  assert.ok(!encoded.includes("private"));
  const decoded = await plan.decodeLongPlan(bytes(encoded));
  const restored = await plan.restoreLongPlan(decoded, id, sha, 2, async () => fragment, () => true);
  assert.equal(restored.note, draft.note);
  await assert.rejects(plan.restoreLongPlan(decoded, id, sha, 2, async () => ({ ...fragment, text: "changed!" }), () => true));
  await assert.rejects(plan.restoreLongPlan(decoded, id, "b".repeat(64), 2, async () => fragment, () => true));
  await assert.rejects(plan.restoreLongPlan(decoded, id, sha, 2, async () => fragment, () => false));
});
test("rejects altered metadata and oversized files", async () => {
  const encoded = await plan.encodeLongPlan(message.previewLongMessageDraft(fragment, 0, 4));
  const altered = JSON.parse(encoded); altered.plan.end = 3;
  await assert.rejects(plan.decodeLongPlan(bytes(JSON.stringify(altered))));
  await assert.rejects(plan.decodeLongPlan(bytes("x".repeat(2049))));
});
