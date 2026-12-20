import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";
globalThis.crypto ??= webcrypto;
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected dependency ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const windows = load("migration-message-window");
const multi = load("migration-multi-window", { "./migration-message-window": windows });
const batch = load("migration-batch");
const plan = load("migration-passage-plan", {
  "./migration-batch": batch, "./migration-multi-window": multi, "./migration-message-window": windows,
});
const sha = "a".repeat(64), id = "private-conversation-id@42";
function page(offset) {
  return { conversation_id: id, source_sha256: sha, offset, total: 8, next_offset: offset === 0 ? 4 : null,
    messages: Array.from({ length: 4 }, (_, i) => ({ role: "user", text: `Selected ${offset + i} private remainder`, truncated: false })) };
}
const draft = multi.previewMultiWindowDraft([0, 4].map(offset => ({ window: page(offset), passages: [{ index: 0, start: 0, end: 10 }] })));
const bytes = text => new TextEncoder().encode(text);
test("portable passage plans omit content and reconstruct from exact original pages", async () => {
  const encoded = await plan.encodeMigrationPassagePlan(draft);
  for (const privateText of ["private-conversation-id", "Selected", "private remainder"]) assert.ok(!encoded.includes(privateText));
  const decoded = await plan.decodeMigrationPassagePlan(bytes(encoded));
  const offsets = [];
  const restored = await plan.restoreMigrationPassagePlan(decoded, id, sha, async offset => { offsets.push(offset); return page(offset); }, () => true);
  assert.deepEqual(offsets, [0, 4]); assert.equal(restored.note, draft.note);
});

test("single-page plans retain exact reviewed text and reject changed source passages", async () => {
  const selected = windows.previewWindowDraft(page(4), [{ index: 1, start: 0, end: 10 }]);
  const single = { note: selected.note, title: selected.title, pages: [selected] };
  const encoded = await plan.encodeMigrationPassagePlan(single);
  const decoded = await plan.decodeMigrationPassagePlan(bytes(encoded));
  assert.equal(decoded.pages.length, 1);
  const restored = await plan.restoreMigrationPassagePlan(decoded, id, sha, async offset => page(offset), () => true);
  assert.equal(restored.note, single.note);
  await assert.rejects(plan.restoreMigrationPassagePlan(decoded, id, sha, async offset => {
    const result = page(offset); result.messages[1].text = "Changed source"; return result;
  }, () => true), /differs/);
});
test("rejects malformed, altered, mismatched and cancelled plans", async () => {
  const encoded = await plan.encodeMigrationPassagePlan(draft);
  const envelope = JSON.parse(encoded);
  const changed = structuredClone(envelope); changed.plan.pages[0].passages[0].end--;
  await assert.rejects(plan.decodeMigrationPassagePlan(bytes(JSON.stringify(changed))), /integrity/);
  const extra = structuredClone(envelope); extra.plan.path = "private";
  await assert.rejects(plan.decodeMigrationPassagePlan(bytes(JSON.stringify(extra))));
  await assert.rejects(plan.decodeMigrationPassagePlan(bytes("x".repeat(4097))));
  const decoded = await plan.decodeMigrationPassagePlan(bytes(encoded));
  let calls = 0;
  await assert.rejects(plan.restoreMigrationPassagePlan(decoded, id, "b".repeat(64), async () => { calls++; return page(0); }, () => true));
  assert.equal(calls, 0);
  let current = true;
  await assert.rejects(plan.restoreMigrationPassagePlan(decoded, id, sha, async offset => { current = false; return page(offset); }, () => current));
  await assert.rejects(plan.restoreMigrationPassagePlan(decoded, id, sha, async offset => {
    const result = page(offset); if (offset === 4) result.messages[0].text = "Changed selected text"; return result;
  }, () => true), /differs/);
});
